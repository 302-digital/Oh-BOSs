from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit, urlunsplit

from .prompts import CART_MARKER, HANDOVER_MARKER, LANG_MARKER

URLS = re.compile(
    r"\[((?:[^\[\]\n]|\[[^\[\]\n]*\])+)\]\(([^()\s]+)\)|(https?://[^\s<>()\[\]]+)", re.IGNORECASE
)
_CODE = re.compile(r"^\[([^\[\]]*)\]\s*")
_URL_TAIL = ".,;:!?\"'»"
_PROTECTED = re.compile(
    rf"{URLS.pattern}|^[ \t]*(?:{CART_MARKER}|{HANDOVER_MARKER}|{LANG_MARKER}).*$",
    re.IGNORECASE | re.MULTILINE,
)
_SAFE_URL = re.compile(r"https://[^\s()<>\"'\[\]]+")


class LinkPolicy:
    def __init__(self, hosts, prefixes=(), prefix: str = ""):
        self.hosts = {h.lower() for h in hosts if h}
        self.prefixes = tuple(sorted({p.strip("/") for p in prefixes if p and p.strip("/")}))
        self.prefix = prefix.strip("/")

    def allowed(self, url: str) -> bool:
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").lower()
        except ValueError:
            return False
        return parts.scheme.lower() in ("http", "https") and host in self.hosts

    def page(self, url: str) -> str:
        try:
            path = unquote(urlsplit(url).path).rstrip("/")
        except ValueError:
            return ""
        return self._strip(path)

    def _strip(self, path: str) -> str:
        for p in self.prefixes:
            if path == "/" + p or path.startswith("/" + p + "/"):
                return path[len(p) + 1 :] or "/"
        return path

    def link(self, url: str) -> str | None:
        if not self.allowed(url):
            return None
        parts = urlsplit(url)
        if not self.prefixes and not self.prefix:
            return url
        path = self._strip(parts.path or "/") or "/"
        if self.prefix:
            path = "/" + self.prefix + (path if path != "/" else "")
        return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


def sanitize_links(text: str, policy: LinkPolicy) -> str:
    def one(m: re.Match) -> str:
        if m[3]:
            url = m[3].rstrip(_URL_TAIL)
            return (policy.link(url) or "") + m[3][len(url) :]
        label = URLS.sub(lambda inner: inner[3] or inner[1], m[1])
        if code := _CODE.match(label):
            label = label[code.end() :].strip() or code[1].strip() or label
        url = policy.link(m[2])
        return f"[{label}]({url})" if url else label

    return URLS.sub(one, text)


def _fold(text: str) -> str:
    return "".join(c.lower() if len(c.lower()) == 1 else c for c in text)


def _words(text: str) -> list[str]:
    return re.findall(r"\w+(?:[-'.&+]\w+)*", _fold(text))


def _contains(words: list[str], run: list[str]) -> bool:
    n = len(run)
    return any(words[i : i + n] == run for i in range(len(words) - n + 1))


def product_phrases(products) -> dict[tuple[str, ...], object | None]:
    names = [[_words(n) for n in sorted(set(p.names.values())) if n.strip()] for p in products]
    out: dict[tuple[str, ...], object | None] = {}
    for i, product in enumerate(products):
        for words in names[i]:
            if not words:
                continue
            key = tuple(words)
            shared = any(
                _contains(other, words) for j, pair in enumerate(names) if j != i for other in pair
            )
            if key in out and out[key] is not product:
                shared = True
            out[key] = None if shared else product
    return out


def link_products(text: str, products, policy: LinkPolicy) -> str:
    phrases = product_phrases(products)
    if not phrases:
        return text
    linked = {policy.page(m[2]) for m in URLS.finditer(text) if m[2]}
    ordered = sorted(phrases, key=lambda k: (-len(" ".join(k)), k))
    mention = re.compile(
        r"(?<!\w)(?:"
        + "|".join("(" + r"[ \t ]+".join(re.escape(w) for w in key) + ")" for key in ordered)
        + r")(?!\w)"
    )

    def segment(part: str) -> str:
        out, pos = [], 0
        for m in mention.finditer(_fold(part)):
            product = phrases[ordered[m.lastindex - 1]]
            url = getattr(product, "url", None) or ""
            if not _SAFE_URL.fullmatch(url) or not policy.allowed(url):
                continue
            target = policy.link(url) or url
            if policy.page(target) in linked:
                continue
            linked.add(policy.page(target))
            label = part[m.start() : m.end()].replace("[", "(").replace("]", ")")
            out += [part[pos : m.start()], f"[{label}]({target})"]
            pos = m.end()
        return "".join(out) + part[pos:]

    out, pos = [], 0
    for m in _PROTECTED.finditer(text):
        out += [segment(text[pos : m.start()]), m[0]]
        pos = m.end()
    return "".join(out) + segment(text[pos:])
