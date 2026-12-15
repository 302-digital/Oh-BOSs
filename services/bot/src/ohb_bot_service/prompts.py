from __future__ import annotations

import re
from dataclasses import dataclass

HANDOVER_MARKER = "#operator"
CART_MARKER = "#cart"
LANG_MARKER = "#lang"
CART_MAX_LINES, CART_MAX_QTY = 15, 20
MEDIA = "[photo/file]"
OPERATOR_PREFIX = "[operator] "

_LANG_LINE = re.compile(r"^#lang\s*:?\s*([A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})?)\s*$", re.IGNORECASE)
_CART_ITEM = re.compile(
    r"^(?P<code>\S.*?)(?:(?:\s+[x*х]|\s*×)\s*(?P<qty>\d+)|\s+(?P<qty2>\d+))?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Reply:
    text: str
    cart: list[list] | None = None
    handover: bool = False
    lang: str | None = None
    cart_marker: bool = False


def _marker(line: str) -> str | None:
    word = line.strip().lower()
    if word == HANDOVER_MARKER:
        return "operator"
    if word.startswith(CART_MARKER) and (len(word) == len(CART_MARKER) or not word[5].isalnum()):
        return "cart"
    if word.startswith(LANG_MARKER) and (len(word) == len(LANG_MARKER) or not word[5].isalnum()):
        return "lang"
    return None


def parse_cart(spec: str) -> list[list] | None:
    qty: dict[str, int] = {}
    for item in re.split(r"[,;]", spec):
        m = _CART_ITEM.match(item.strip())
        if not m:
            continue
        code = m["code"].strip("[]").strip()
        if code:
            qty[code] = qty.get(code, 0) + int(m["qty"] or m["qty2"] or 1)
    lines = [[code, max(1, min(n, CART_MAX_QTY))] for code, n in qty.items()][:CART_MAX_LINES]
    return lines or None


def parse_reply(text: str) -> Reply:
    keep: list[str] = []
    cart_spec: str | None = None
    handover = False
    lang: str | None = None
    for line in text.splitlines():
        kind = _marker(line)
        if kind is None:
            keep.append(line)
        elif kind == "operator":
            handover = True
        elif kind == "cart":
            cart_spec = line.strip()[len(CART_MARKER) :].lstrip(" :")
        else:
            m = _LANG_LINE.match(line.strip())
            if m:
                lang = m[1].lower().replace("-", "_")
    body = "\n".join(keep).strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    cart = parse_cart(cart_spec) if cart_spec is not None else None
    return Reply(
        text=body, cart=cart, handover=handover, lang=lang, cart_marker=cart_spec is not None
    )


def money(amount: float, currency: str, decimals: int = 2) -> str:
    return f"{float(amount):.{decimals}f} {currency}".strip()


def cart_line(cart: dict, label: str, total: str, url: str, decimals: int = 2) -> str | None:
    if not url or not cart.get("lines"):
        return None
    amount = cart.get("amount_total")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        return f"[{label}]({url})"
    return f"[{label}]({url}) — {total} {money(amount, cart.get('currency') or '', decimals)}"
