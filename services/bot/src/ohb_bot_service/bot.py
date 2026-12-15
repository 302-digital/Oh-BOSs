from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from .ai import AIClient, AIResponse
from .catalog import CatalogSource, Product, catalog_block
from .config import Settings
from .links import LinkPolicy, link_products, sanitize_links
from .odoo import OdooError, html_to_text
from .profile import Context, Lang, parse_context, render_rules
from .prompts import MEDIA, OPERATOR_PREFIX, Reply, cart_line, parse_reply
from .usage import log_usage
from .wiki import wiki_text

_logger = logging.getLogger("ohb_bot")
CACHE = {"type": "ephemeral", "ttl": "1h"}
LEAD_FIELDS = ["id", "partner_id", "ohb_bot_dialog_mode", "won_status", "ohb_bot_channel_id"]


class Bot:
    def __init__(self, settings: Settings, odoo, ai: AIClient | None = None):
        self.s = settings
        self.odoo = odoo
        self.ai = ai
        self.catalog = CatalogSource(odoo, settings.catalog_limit)
        self._comment_subtype: int | None = None

    @property
    def comment_subtype(self) -> int | None:
        if self._comment_subtype is None:
            self._comment_subtype = self.odoo.xmlid("mail.mt_comment")
        return self._comment_subtype

    def _comment_domain(self) -> list:
        domain = [("model", "=", "crm.lead"), ("message_type", "=", "comment")]
        if self.comment_subtype:
            domain.append(("subtype_id", "=", self.comment_subtype))
        return domain

    def lead(self, lead_id: int) -> dict | None:
        rows = self.odoo.search_read("crm.lead", [("id", "=", lead_id)], LEAD_FIELDS, limit=1)
        return rows[0] if rows else None

    def context(self, lead_id: int) -> Context:
        return parse_context(self.odoo.call("crm.lead", "ohb_bot_context", ids=[lead_id]))

    def history(self, lead_id: int, customer_id: int) -> list[dict]:
        rows = self.odoo.search_read(
            "mail.message",
            [*self._comment_domain(), ("res_id", "=", lead_id)],
            ["id", "author_id", "body", "attachment_ids"],
            limit=self.s.history_limit,
            order="id desc",
        )
        out = []
        for r in reversed(rows):
            author = r["author_id"] and r["author_id"][0]
            if author == customer_id:
                who = "customer"
            elif author == self.odoo.partner_id:
                who = "bot"
            else:
                who = "operator"
            text = html_to_text(r["body"])
            if not text and r.get("attachment_ids"):
                text = MEDIA
            out.append({"id": r["id"], "who": who, "text": text})
        return out

    @staticmethod
    def messages(history: list[dict]) -> list[dict]:
        out: list[dict] = []
        for m in history:
            if not m["text"]:
                continue
            role = "user" if m["who"] == "customer" else "assistant"
            text = OPERATOR_PREFIX + m["text"] if m["who"] == "operator" else m["text"]
            if not out and role == "assistant":
                continue
            if out and out[-1]["role"] == role:
                out[-1]["content"] += "\n\n" + text
            else:
                out.append({"role": role, "content": text})
        return out

    def pending(self, hours: int) -> list[tuple[int, int]]:
        since = (datetime.now(UTC) - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        rows = self.odoo.search_read(
            "mail.message",
            [*self._comment_domain(), ("date", ">=", since)],
            ["id", "res_id", "author_id"],
            limit=5000,
            order="id desc",
        )
        last: dict[int, dict] = {}
        for r in rows:
            last.setdefault(r["res_id"], r)
        if not last:
            return []
        leads = self.odoo.search_read(
            "crm.lead",
            [
                ("id", "in", sorted(last)),
                ("ohb_bot_dialog_mode", "=", "bot"),
                ("won_status", "=", "pending"),
                ("ohb_bot_channel_id", "!=", False),
                ("partner_id", "!=", False),
            ],
            ["id", "partner_id"],
            limit=len(last),
        )
        out = []
        for lead in leads:
            r = last[lead["id"]]
            if r["author_id"] and r["author_id"][0] == lead["partner_id"][0]:
                out.append((lead["id"], r["id"]))
        return sorted(out)

    def dry_run_answered(self, lead_id: int, message_id: int) -> bool:
        return bool(
            self.odoo.search_read(
                "mail.message",
                [
                    ("model", "=", "crm.lead"),
                    ("res_id", "=", lead_id),
                    ("id", ">", message_id),
                    ("author_id", "=", self.odoo.partner_id),
                ],
                ["id"],
                limit=1,
            )
        )

    def system(self, ctx: Context, products: list[Product], wiki: str) -> list[dict]:
        catalog, info = catalog_block(products, ctx, self.s.catalog_max_chars)
        if info["compact"] or info["dropped"]:
            _logger.warning(
                "catalog block over %s chars: %s products without text lines, %s left out",
                self.s.catalog_max_chars,
                info["compact"],
                info["dropped"],
            )
        blocks = [render_rules(ctx), wiki, catalog]
        return [{"type": "text", "text": t, "cache_control": CACHE} for t in blocks if t]

    def wiki(self, ctx: Context) -> str:
        if not ctx.wiki:
            return ""
        return wiki_text(self.odoo, ctx.placeholders(), self.s.wiki_max_chars)

    def policy(self, ctx: Context, lang: Lang | None) -> LinkPolicy:
        prefixes = [x.iso for x in ctx.languages if x.code != ctx.default_lang]
        prefix = lang.iso if lang and lang.code != ctx.default_lang else ""
        return LinkPolicy(ctx.link_hosts, prefixes, prefix)

    def handle(self, lead_id: int, message_id: int) -> str:
        lead = self.lead(lead_id)
        if lead is None:
            return self._done(lead_id, message_id, "not_found")
        if lead["ohb_bot_dialog_mode"] != "bot":
            return self._done(lead_id, message_id, "operator")
        if lead.get("won_status") in ("won", "lost") or not lead["partner_id"]:
            return self._done(lead_id, message_id, "closed")
        history = self.history(lead_id, lead["partner_id"][0])
        if not history or history[-1]["id"] != message_id or history[-1]["who"] != "customer":
            return self._done(lead_id, message_id, "stale")
        messages = self.messages(history)
        if not messages or messages[-1]["role"] != "user":
            return self._done(lead_id, message_id, "nothing_to_answer")
        ctx = self.context(lead_id)
        if self.s.dry_run:
            if self.dry_run_answered(lead_id, message_id):
                return self._done(lead_id, message_id, "stale")
            self.odoo.call("crm.lead", "ohb_bot_dry_run_note", ids=[lead_id])
            return self._done(lead_id, message_id, "dry_run")
        if self.ai is None:
            raise RuntimeError("no AI client configured")
        products = self.catalog.read(ctx)
        response: AIResponse = self.ai.create(
            model=self.s.model,
            max_tokens=self.s.max_tokens,
            system=self.system(ctx, products, self.wiki(ctx)),
            messages=messages,
            effort=self.s.effort or None,
        )
        log_usage(self.s.prices, lead_id, response.model or self.s.model, response.usage)
        reply = parse_reply(response.text)
        if not response.complete or not reply.text:
            _logger.warning("no answer for lead %s (stop_reason=%s)", lead_id, response.stop_reason)
            return self._done(lead_id, message_id, "no_answer")
        lang = ctx.reply_lang(reply.lang)
        policy = self.policy(ctx, lang)
        body = reply.text
        line = self.cart(lead_id, ctx, reply, products, lang, policy)
        if line:
            body += "\n\n" + line
        body = sanitize_links(body, policy)
        try:
            body = link_products(body, products, policy)
        except Exception as exc:
            _logger.warning("lead %s: product names not linked: %r", lead_id, exc)
        body = sanitize_links(body, policy)
        posted = self.odoo.call("crm.lead", "ohb_bot_reply", ids=[lead_id], body=body)
        if not posted:
            return self._done(lead_id, message_id, "taken_over")
        if reply.handover:
            try:
                self.odoo.call("crm.lead", "ohb_bot_handover", ids=[lead_id])
            except OdooError as exc:
                _logger.error("lead %s: reply sent, but the hand-over failed: %s", lead_id, exc)
                return self._done(lead_id, message_id, "handover_failed")
            return self._done(lead_id, message_id, "handover")
        return self._done(lead_id, message_id, "answered")

    @staticmethod
    def in_stock(lead_id: int, lines: list[list], products: list[Product]) -> list[list] | None:
        empty = {
            p.code for p in products if p.code and p.available is not None and p.available <= 0
        }
        dropped = [code for code, _ in lines if code in empty]
        if dropped:
            _logger.warning("lead %s: out of stock, not put into the cart: %s", lead_id, dropped)
        return [line for line in lines if line[0] not in empty] or None

    def cart(
        self,
        lead_id: int,
        ctx: Context,
        reply: Reply,
        products: list[Product],
        lang: Lang,
        policy: LinkPolicy,
    ) -> str | None:
        if not reply.cart:
            return None
        if not ctx.cart:
            _logger.warning("lead %s: cart marker ignored, the shop has no cart", lead_id)
            return None
        lines = self.in_stock(lead_id, reply.cart, products)
        if not lines:
            return None
        try:
            cart = self.odoo.call("crm.lead", "ohb_bot_make_cart", ids=[lead_id], lines=lines)
        except Exception as exc:
            _logger.warning("lead %s: cart %s not made: %s", lead_id, lines, exc)
            return None
        if not isinstance(cart, dict):
            _logger.warning("lead %s: cart %s not made (%r)", lead_id, lines, cart)
            return None
        if cart.get("unknown"):
            _logger.warning("lead %s: cart codes not found: %s", lead_id, cart["unknown"])
        url = cart.get("url")
        link = policy.link(url) if isinstance(url, str) else None
        if not link:
            _logger.warning("lead %s: cart link %r is not on an allowed host", lead_id, url)
            return None
        line = cart_line(
            cart,
            ctx.string(lang.code, "cart_open"),
            ctx.string(lang.code, "cart_total"),
            link,
            ctx.currency.decimals,
        )
        if line:
            _logger.info("lead %s: cart %s made", lead_id, cart.get("order_name"))
        return line

    @staticmethod
    def _done(lead_id: int, message_id: int, outcome: str) -> str:
        _logger.info("lead %s message %s: %s", lead_id, message_id, outcome)
        return outcome
