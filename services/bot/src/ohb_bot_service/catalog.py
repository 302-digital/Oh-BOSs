from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from urllib.parse import urljoin

from .odoo import OdooError
from .profile import Context
from .prompts import money

_logger = logging.getLogger("ohb_bot")

TEXT_MAX = 250
DEMO_MARK = "[DEMO]"
PAGE_SIZE = 200
RECHECK_SECONDS = 600.0
STANDARD_FIELDS = ["id", "name", "default_code", "list_price", "categ_id", "description_sale"]
STANDARD_TRANSLATED = ["id", "name", "description_sale"]


@dataclass(frozen=True)
class Attr:
    label: str
    text: dict[str, str]


@dataclass(frozen=True)
class Product:
    code: str
    names: dict[str, str]
    category: dict[str, str] = field(default_factory=dict)
    price: float = 0.0
    currency: str = ""
    available: float | None = None
    url: str | None = None
    is_demo: bool = False
    header: tuple[Attr, ...] = ()
    texts: tuple[Attr, ...] = ()


def _str(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _by_lang(value, langs: list[str]) -> dict[str, str]:
    if isinstance(value, dict):
        return {code: _str(value.get(code)) for code in langs if _str(value.get(code))}
    text = _str(value)
    return {code: text for code in langs} if text else {}


def _clip(text: str, limit: int = TEXT_MAX) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def multi(texts: dict[str, str], ctx: Context, limit: int = TEXT_MAX) -> str:
    items = [(lang.iso, _clip(texts.get(lang.code, ""), limit)) for lang in ctx.languages]
    items = [(iso, t) for iso, t in items if t]
    if not items:
        return ""
    if len({t for _, t in items}) == 1:
        return items[0][1]
    return " ".join(f"[{iso}] {t}" for iso, t in items)


def _url(value, ctx: Context) -> str | None:
    url = _str(value)
    if not url or any(c.isspace() for c in url):
        return None
    if url.startswith("/") and ctx.public_url:
        url = urljoin(ctx.public_url.rstrip("/") + "/", url.lstrip("/"))
    return url if url.startswith(("https://", "http://")) else None


def _selected(ctx: Context, attributes: list[dict]) -> list[tuple[str, str, bool]]:
    langs = [ctx.default_lang, *ctx.lang_codes]
    names = {}
    for a in attributes:
        code = _str(a.get("code"))
        if code:
            texts = _by_lang(a.get("name"), langs)
            names[code] = next((texts[c] for c in langs if c in texts), code)
    out = [(f.key, f.label, f.in_header) for f in ctx.profile.fields]
    if ctx.profile.all_attributes:
        chosen = {key for key, _, _ in out}
        out += [(code, names[code], False) for code in sorted(names) if code not in chosen]
    return out


def map_catalog(data: dict, ctx: Context) -> list[Product]:
    langs = ctx.lang_codes
    attributes = [a for a in data.get("attributes") or [] if isinstance(a, dict)]
    values = {
        _str(a.get("code")): {
            _str(v.get("code")): _by_lang(v.get("name"), langs)
            for v in a.get("values") or []
            if isinstance(v, dict)
        }
        for a in attributes
    }
    selected = _selected(ctx, attributes)
    out = []
    for p in data.get("products") or []:
        if not isinstance(p, dict):
            continue
        own = {_str(a.get("code")): a for a in p.get("attributes") or [] if isinstance(a, dict)}
        header, texts = [], []
        for key, label, in_header in selected:
            a = own.get(key)
            if not a:
                continue
            if a.get("text"):
                text = _by_lang(a.get("text"), langs)
            else:
                text = {}
                for code in langs:
                    names = [
                        values.get(key, {}).get(_str(v), {}).get(code) or _str(v)
                        for v in a.get("values") or []
                    ]
                    if any(names):
                        text[code] = ", ".join(n for n in names if n)
            if text:
                (header if in_header else texts).append(Attr(label=label, text=text))
        description = _by_lang(p.get("description"), langs)
        if description:
            texts.append(Attr(label="description", text=description))
        category = p.get("category") if isinstance(p.get("category"), dict) else {}
        available = p.get("available_qty")
        out.append(
            Product(
                code=_str(p.get("code")),
                names=_by_lang(p.get("name"), langs),
                category=_by_lang(category.get("path") or category.get("name"), langs),
                price=float(p.get("price") or 0.0),
                currency=_str(p.get("currency")) or ctx.currency.code,
                available=float(available)
                if isinstance(available, (int, float)) and not isinstance(available, bool)
                else None,
                url=_url(p.get("url"), ctx),
                is_demo=p.get("is_demo") is True,
                header=tuple(header),
                texts=tuple(texts),
            )
        )
    return out


class CatalogSource:
    def __init__(self, odoo, limit: int = 300, recheck_seconds: float = RECHECK_SECONDS, clock=None):
        self.odoo = odoo
        self.limit = limit
        self.recheck_seconds = recheck_seconds
        self.clock = clock or time.monotonic
        self.mode = "catalog"
        self._fallback_since: float | None = None
        self._state: dict[str, object] = {}

    def _note(self, key: str, state, message: str, *args) -> None:
        if self._state.get(key) != state:
            self._state[key] = state
            if state:
                _logger.warning(message, *args)

    def read(self, ctx: Context) -> list[Product]:
        if self.mode == "standard" and self.clock() - (self._fallback_since or 0) >= self.recheck_seconds:
            self.mode = "catalog"
        if self.mode == "catalog":
            try:
                return self._read_catalog(ctx)
            except OdooError as exc:
                if not exc.method_missing:
                    raise
                _logger.info("catalog: ohb_catalog_read is not available, reading standard fields")
                self.mode = "standard"
                self._fallback_since = self.clock()
        return self._read_standard(ctx)

    def _read_catalog(self, ctx: Context) -> list[Product]:
        products: list[dict] = []
        attributes: dict[str, dict] = {}
        offset, total = 0, None
        while len(products) < self.limit:
            size = min(PAGE_SIZE, self.limit - len(products))
            page = self.odoo.call(
                "product.template",
                "ohb_catalog_read",
                langs=ctx.lang_codes,
                limit=size,
                offset=offset,
            )
            if not isinstance(page, dict):
                raise OdooError("ohb_catalog_read returned no object")
            for a in page.get("attributes") or []:
                if isinstance(a, dict) and a.get("code"):
                    attributes.setdefault(a["code"], a)
            rows = page.get("products") or []
            products.extend(rows)
            total = page.get("total") if isinstance(page.get("total"), int) else None
            offset += len(rows)
            if len(rows) < size or (total is not None and offset >= total):
                break
        self._note(
            "limit",
            total is not None and total > len(products),
            "catalog: %s of %s products read (OHB_BOT_CATALOG_LIMIT)",
            len(products),
            total,
        )
        return map_catalog({"attributes": list(attributes.values()), "products": products}, ctx)

    def _read_standard(self, ctx: Context) -> list[Product]:
        langs = ctx.lang_codes
        domain = [("sale_ok", "=", True)]
        first = self.odoo.search_read(
            "product.template",
            domain,
            STANDARD_FIELDS,
            limit=self.limit,
            order="id",
            context={"lang": langs[0]},
        )
        if not first:
            return []
        ids = [r["id"] for r in first]
        rows = {langs[0]: {r["id"]: r for r in first}}
        for code in langs[1:]:
            rows[code] = {
                r["id"]: r
                for r in self.odoo.search_read(
                    "product.template",
                    [*domain, ("id", "in", ids)],
                    STANDARD_TRANSLATED,
                    limit=len(ids),
                    context={"lang": code},
                )
            }
        out = []
        for r in first:
            names = {c: _str(rows[c].get(r["id"], {}).get("name")) for c in langs}
            desc = {c: _str(rows[c].get(r["id"], {}).get("description_sale")) for c in langs}
            categ = r.get("categ_id")
            category = (
                _by_lang(categ[1], langs) if isinstance(categ, list) and len(categ) > 1 else {}
            )
            out.append(
                Product(
                    code=_str(r.get("default_code")),
                    names={c: n for c, n in names.items() if n},
                    category=category,
                    price=float(r.get("list_price") or 0.0),
                    currency=ctx.currency.code,
                    texts=(Attr("description", {c: d for c, d in desc.items() if d}),)
                    if any(desc.values())
                    else (),
                )
            )
        return out


def _name_key(p: Product, ctx: Context) -> str:
    return p.names.get(ctx.default_lang) or next(iter(sorted(p.names.values())), "")


def catalog_block(products: list[Product], ctx: Context, max_chars: int | None = None):
    if not products:
        return "CATALOG\n(The catalog is empty: no product can be recommended yet.)", {
            "compact": 0,
            "dropped": 0,
        }
    currency = ctx.currency.code or "the shop currency"
    legend = (
        f"CATALOG (prices in {currency} unless stated; available = units in stock now, "
        "0 = out of stock; no available = stock unknown, do not state it; "
        f"{DEMO_MARK} = demo product, offer it like any other; a URL at the end = page of the "
        "product in the shop)"
    )
    rows = []
    for p in products:
        name = multi(p.names, ctx) or p.code or "?"
        head = [
            f"[{p.code}] {name}" if p.code else name,
            multi(p.category, ctx),
            money(p.price, p.currency or ctx.currency.code, ctx.currency.decimals),
            f"available: {p.available:g}" if p.available is not None else "",
            DEMO_MARK if p.is_demo else "",
            *(f"{a.label}: {t}" for a in p.header if (t := multi(a.text, ctx))),
            p.url or "",
        ]
        line = "- " + " | ".join(h for h in head if h)
        texts = [f"  {a.label}: {t}" for a in p.texts if (t := multi(a.text, ctx))]
        rows.append(((_name_key(p, ctx).lower(), p.code, line, tuple(texts)), line, texts))
    rows.sort(key=lambda r: r[0])
    rows = [(line, texts) for _, line, texts in rows]
    dropped = 0
    if max_chars is not None:
        used = len(legend) + sum(len(h) + 1 for h, _ in rows)
        while rows and used > max_chars:
            used -= len(rows.pop()[0]) + 1
            dropped += 1
        budget, full = max_chars - used, []
        for _, texts in rows:
            extra = sum(len(t) + 1 for t in texts)
            full.append(extra <= budget)
            if extra <= budget:
                budget -= extra
    else:
        full = [True] * len(rows)
    lines = [legend]
    for (head, texts), keep in zip(rows, full, strict=True):
        lines.append(head)
        if keep:
            lines.extend(texts)
    compact = sum(1 for (_, t), k in zip(rows, full, strict=True) if t and not k)
    return "\n".join(lines), {"compact": compact, "dropped": dropped}
