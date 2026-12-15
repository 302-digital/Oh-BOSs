import html
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from markupsafe import Markup, escape

LINK_RE = re.compile(r"\[((?:[^\[\]\n]|\[[^\[\]\n]*\])+)\]\((https?://[^\s()<>\"']+)\)")
CODE_PREFIX_RE = re.compile(r"^\[[^\[\]]*\]\s*")
NEWLINE_RE = re.compile(r"\r\n|\r|\n")
PARAGRAPH_RE = re.compile(r"(?:<br/>\s*){2,}")
SPACE_RE = re.compile(r"[ \t\r\n\f\v]+")


def parse_hosts(value):
    return {h.strip().lower() for h in (value or "").split(",") if h.strip()}


def url_host(url):
    try:
        return (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""


def allowed_url(url, hosts):
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    if hosts is None:
        return parts.scheme in ("http", "https") and bool(host)
    return (
        parts.scheme == "https"
        and bool(host)
        and host in hosts
        and not parts.username
        and not parts.password
    )


def text_to_html(text, hosts):
    parts, pos = [], 0
    for match in LINK_RE.finditer(text):
        label, url = match.group(1).strip(), match.group(2)
        label = CODE_PREFIX_RE.sub("", label) or label
        parts.append(escape(text[pos : match.start()]))
        if label and allowed_url(url, hosts):
            parts.append(Markup('<a href="%s" target="_blank" rel="noopener">%s</a>') % (url, label))
        else:
            parts.append(escape(match.group(0)))
        pos = match.end()
    parts.append(escape(text[pos:]))
    body = NEWLINE_RE.sub("<br/>", str(Markup("").join(parts)))
    return Markup("".join(f"<p>{p}</p>" for p in PARAGRAPH_RE.split(body)))


def tg_escape(text):
    return html.escape(text or "", quote=False)


class _TelegramHTML(HTMLParser):
    BLOCKS = {
        "p",
        "div",
        "ul",
        "ol",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "pre",
        "table",
        "tr",
    }
    SKIP = {"script", "style", "head", "title"}
    STYLE = {"b": "b", "strong": "b", "i": "i", "em": "i"}

    def __init__(self, hosts):
        super().__init__(convert_charrefs=True)
        self.hosts = hosts
        self.out = []
        self.stack = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "br":
            self.out.append("\n")
        elif tag in self.BLOCKS:
            self.out.append("\n\n" if tag == "p" else "\n")
            if tag == "li":
                self.out.append("- ")
        elif tag in self.STYLE:
            self.out.append(f"<{self.STYLE[tag]}>")
            self.stack.append((tag, f"</{self.STYLE[tag]}>"))
        elif tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            inside_link = any(t == "a" and c for t, c in self.stack)
            if allowed_url(href, self.hosts) and not inside_link:
                self.out.append(f'<a href="{html.escape(href, quote=True)}">')
                self.stack.append(("a", "</a>"))
            else:
                self.stack.append(("a", ""))

    def handle_startendtag(self, tag, attrs):
        if tag == "br":
            self.out.append("\n")
        elif tag not in self.STYLE and tag != "a":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCKS and tag != "li":
            self.out.append("\n\n" if tag == "p" else "\n")
        elif (tag in self.STYLE or tag == "a") and any(t == tag for t, _c in self.stack):
            while self.stack:
                open_tag, closing = self.stack.pop()
                self.out.append(closing)
                if open_tag == tag:
                    break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(tg_escape(SPACE_RE.sub(" ", data)))

    def result(self):
        self.close()
        while self.stack:
            self.out.append(self.stack.pop()[1])
        text = "".join(self.out)
        text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"<(b|i)>(\s*)</\1>", r"\2", text)
        text = re.sub(r'<a href="[^"]*">(\s*)</a>', r"\1", text)
        return text.strip()


def html_to_telegram(body, hosts=None):
    if not body or not str(body).strip():
        return ""
    parser = _TelegramHTML(hosts)
    parser.feed(str(body))
    return parser.result()
