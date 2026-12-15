from __future__ import annotations

import copy
import socket
from types import SimpleNamespace

import pytest

from ohb_bot_service.ai import AIResponse
from ohb_bot_service.bot import Bot
from ohb_bot_service.config import Settings
from ohb_bot_service.odoo import OdooError

BOT_UID, BOT_PARTNER, CUSTOMER, OPERATOR_PARTNER = 50, 500, 900, 770
LEAD = 7
COMMENT, NOTE = 1, 2
SHOP_HOST = "shop.example.test"
TOKEN = "test-webhook-token"  # noqa: S105

RU = "Русский"
AZ_HELLO = "Salam! Quru dəri üçün krem var?"
RU_HELLO = (
    "Здравствуйте! "
    "Есть крем?"
)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError(f"network access attempted in a test: {args!r}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    for name in list(__import__("os").environ):
        if name.startswith("OHB_BOT_") or name.startswith("ANTHROPIC_"):
            monkeypatch.delenv(name)


def context_doc(**over) -> dict:
    doc = {
        "version": 1,
        "shop": {
            "name": "Sample Shop",
            "currency": {"code": "AZN", "symbol": "m", "position": "after", "decimals": 2},
            "languages": [
                {"code": "az_AZ", "iso": "az", "name": "Azerbaijani"},
                {"code": "ru_RU", "iso": "ru", "name": "Russian"},
                {"code": "en_US", "iso": "en", "name": "English"},
            ],
            "default_lang": "az_AZ",
            "public_url": f"https://{SHOP_HOST}",
            "link_hosts": [SHOP_HOST],
        },
        "customer": {"lang": "ru_RU"},
        "capabilities": {"cart": True, "wiki": False},
        "profile": {
            "code": "default",
            "name": "Default",
            "persona": "Friendly and brief.",
            "selection_questions": "Ask what the customer is looking for and the budget.",
            "recommendation_rules": "Suggest two or three products.",
            "prohibited": "",
            "handover_rules": "Hand over on complaints.",
            "extra_rules": "",
            "catalog": {"all_attributes": False, "fields": []},
        },
        "strings": {
            "az_AZ": {
                "cart_open": "Səbəti aç",
                "cart_total": "cəmi",
                "wiki_placeholder": "DOLDURULMAYIB",
            },
            "ru_RU": {
                "cart_open": "Открыть корзину",
                "cart_total": "итого",
                "wiki_placeholder": "ЗАГЛУШКА",
            },
            "en_US": {"cart_open": "Open the cart", "cart_total": "total", "wiki_placeholder": "TBD"},
        },
    }
    for key, value in over.items():
        target = doc
        *path, last = key.split("__")
        for p in path:
            target = target[p]
        target[last] = value
    return doc


def catalog_data(products=None, attributes=None) -> dict:
    return {
        "schema": 1,
        "langs": ["az_AZ", "ru_RU", "en_US"],
        "attributes": attributes or [],
        "products": products if products is not None else [catalog_product()],
    }


def catalog_product(**over) -> dict:
    p = {
        "id": 11,
        "code": "A-014",
        "name": {"az_AZ": "Aqua Glow Cream", "ru_RU": "Aqua Glow Cream", "en_US": "Aqua Glow Cream"},
        "description": {"az_AZ": "", "ru_RU": "", "en_US": ""},
        "category": {"id": 3, "name": {"en_US": "Face"}, "path": {"en_US": "Care / Face"}},
        "brand": "Acme",
        "price": 28.0,
        "currency": "AZN",
        "is_demo": False,
        "image_url": None,
        "available_qty": 5.0,
        "attributes": [],
        "url": f"https://{SHOP_HOST}/shop/aqua-glow-cream-11",
    }
    p.update(over)
    return p


def _match(rec: dict, cond) -> bool:
    field, op, value = cond
    have = rec.get(field)
    if isinstance(have, list) and have and isinstance(have[0], int) and len(have) == 2:
        have_id = have[0]
    else:
        have_id = have
    if op == "=":
        return have_id == value or (value is False and not have)
    if op == "!=":
        return not (have_id == value or (value is False and not have))
    if op == "in":
        return have_id in value
    if op == ">":
        return have_id > value
    if op == ">=":
        return have_id >= value
    if op == "ilike":
        return str(value).lower() in str(have or "").lower()
    raise AssertionError(f"unsupported operator {op}")


class FakeOdoo:
    def __init__(self, mode="bot", catalog=None, standard=None, context=None, pages=None):
        self.uid, self.partner_id = BOT_UID, BOT_PARTNER
        self.lead = {
            "id": LEAD,
            "name": "Telegram dialog",
            "partner_id": [CUSTOMER, "Customer"],
            "ohb_bot_dialog_mode": mode,
            "won_status": "pending",
            "ohb_bot_channel_id": [3, "chat"],
        }
        self.leads = [self.lead]
        self.messages: list[dict] = []
        self.catalog = catalog_data() if catalog is None else catalog
        self.standard = standard or []
        self.context_doc = context or context_doc()
        self.pages = pages or []
        self.cart_result = {
            "url": f"https://{SHOP_HOST}/shop/cart/42?access_token=abc",
            "order_name": "S00042",
            "lines": [["A-014", 1]],
            "amount_total": 28.0,
            "currency": "AZN",
            "unknown": [],
        }
        self.cart_raises = False
        self.page_error: Exception | None = None
        self.calls: list[tuple[str, str, dict]] = []
        self._next = 100

    def say(self, text: str, author: int = CUSTOMER, attachments=(), subtype: int = COMMENT) -> int:
        self._next += 1
        self.messages.append(
            {
                "id": self._next,
                "model": "crm.lead",
                "res_id": LEAD,
                "message_type": "comment",
                "subtype_id": [subtype, "x"],
                "date": "2099-01-01 00:00:00",
                "author_id": [author, "someone"],
                "body": f"<p>{text}</p>" if text else "",
                "attachment_ids": list(attachments),
            }
        )
        return self._next

    def last(self) -> dict:
        return self.messages[-1]

    def called(self, method: str) -> list[dict]:
        return [kw for _, m, kw in self.calls if m == method]

    def xmlid(self, ref: str) -> int | None:
        return COMMENT if ref == "mail.mt_comment" else None

    def fields_get(self, model, fields):
        return {}

    def search_read(self, model, domain, fields, limit=80, offset=0, order=None, context=None):
        self.calls.append((model, "search_read", {"domain": domain, "context": context}))
        if model == "crm.lead":
            rows = self.leads
        elif model == "mail.message":
            rows = self.messages
        elif model == "product.template":
            lang = (context or {}).get("lang")
            rows = [dict(r, name=r["name"].get(lang, r["name"].get("en_US"))) for r in self.standard]
        elif model == "document.page":
            if self.page_error:
                raise self.page_error
            rows = self.pages
        else:
            raise AssertionError(f"unexpected model {model}")
        rows = [r for r in rows if all(_match(r, c) for c in domain)]
        if order == "id desc":
            rows = sorted(rows, key=lambda r: -r["id"])
        elif order == "id":
            rows = sorted(rows, key=lambda r: r["id"])
        rows = rows[offset : offset + limit]
        return [{k: copy.deepcopy(r.get(k)) for k in fields} for r in rows]

    def call(self, model, method, ids=None, context=None, **kwargs):
        self.calls.append((model, method, dict(kwargs, ids=ids)))
        if model == "product.template" and method == "ohb_catalog_read":
            if self.catalog is None:
                raise OdooError(
                    "The method 'product.template.ohb_catalog_read' does not exist",
                    status=404,
                    name="werkzeug.exceptions.NotFound",
                )
            data = copy.deepcopy(self.catalog)
            limit, offset = kwargs.get("limit", 200), kwargs.get("offset", 0)
            data["total"] = len(data["products"])
            data["products"] = data["products"][offset : offset + limit]
            return data
        assert model == "crm.lead", (model, method)
        lead = next(x for x in self.leads if x["id"] == ids[0])
        if method == "ohb_bot_context":
            return copy.deepcopy(self.context_doc)
        if method == "ohb_bot_reply":
            if lead["ohb_bot_dialog_mode"] != "bot":
                return False
            return self.say(kwargs["body"], author=BOT_PARTNER)
        if method == "ohb_bot_handover":
            lead["ohb_bot_dialog_mode"] = "operator"
            return True
        if method == "ohb_bot_make_cart":
            if self.cart_raises:
                raise OdooError("cart failed", status=500)
            return copy.deepcopy(self.cart_result)
        if method == "ohb_bot_dry_run_note":
            return self.say("dry run", author=BOT_PARTNER, subtype=NOTE)
        raise AssertionError(f"unexpected method {method}")


class FakeAI:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests: list[dict] = []

    def create(self, *, model, max_tokens, system, messages, effort=None):
        self.requests.append(
            {
                "model": model,
                "max_tokens": max_tokens,
                "system": copy.deepcopy(system),
                "messages": copy.deepcopy(messages),
                "effort": effort,
            }
        )
        reply = self.replies.pop(0) if self.replies else "OK\n#lang en"
        if isinstance(reply, Exception):
            raise reply
        text, stop = reply if isinstance(reply, tuple) else (reply, "end_turn")
        usage = SimpleNamespace(
            input_tokens=120,
            output_tokens=40,
            cache_read_input_tokens=900,
            cache_creation_input_tokens=0,
        )
        return AIResponse(text=text, stop_reason=stop, model=model, usage=usage)


def settings(**over) -> Settings:
    base = {
        "odoo_url": "https://odoo.example.test",
        "odoo_api_key": "not-a-real-key",
        "webhook_token": TOKEN,
        "llm_api_key": "not-a-real-key",
        "catchup_minutes": 0,
    }
    base.update(over)
    return Settings(**base)


def make_bot(odoo=None, ai=None, **over):
    odoo = odoo or FakeOdoo()
    ai = ai if ai is not None else FakeAI()
    return Bot(settings(**over), odoo, ai), odoo, ai
