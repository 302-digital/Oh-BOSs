import re

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

SEEDS = ("primary", "secondary", "background", "text")

DEFAULT_SEEDS = {
    "primary": "#3d5a80",
    "secondary": "#e9edf2",
    "background": "#f4f5f7",
    "text": "#1f2933",
}

TOKENS = (
    "primary",
    "on-primary",
    "link",
    "page",
    "card",
    "secondary",
    "accent",
    "active-bg",
    "active-text",
    "ink",
    "muted",
    "control-border",
)

TEXT_RATIO = 4.5
UI_RATIO = 3.0

PAIRS = (
    ("ink", "page", TEXT_RATIO),
    ("ink", "card", TEXT_RATIO),
    ("muted", "page", TEXT_RATIO),
    ("muted", "card", TEXT_RATIO),
    ("link", "page", TEXT_RATIO),
    ("link", "card", TEXT_RATIO),
    ("on-primary", "primary", TEXT_RATIO),
    ("ink", "secondary", TEXT_RATIO),
    ("ink", "accent", TEXT_RATIO),
    ("active-text", "active-bg", TEXT_RATIO),
    ("control-border", "page", UI_RATIO),
    ("control-border", "card", UI_RATIO),
)

BLACK = "#000000"
WHITE = "#ffffff"


def is_hex(value):
    return isinstance(value, str) and bool(HEX_RE.match(value))


def normalize(value):
    if not is_hex(value):
        raise ValueError(f"{value!r} is not a #rrggbb colour")
    return value.lower()


def to_rgb(color):
    color = normalize(color)
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))


def to_hex(rgb):
    return "#" + "".join(f"{max(0, min(255, round(c))):02x}" for c in rgb)


def rgb_triplet(color):
    return ", ".join(str(c) for c in to_rgb(color))


def _channel(c):
    c = c / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(color):
    r, g, b = (_channel(c) for c in to_rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def mix(a, b, weight):
    ra, rb = to_rgb(a), to_rgb(b)
    return to_hex(x * (1 - weight) + y * weight for x, y in zip(ra, rb, strict=True))


def is_light(color):
    return contrast(color, BLACK) >= contrast(color, WHITE)


def _push(color, backgrounds, ratio, extreme):
    step = 0
    candidate = color
    while min(contrast(candidate, bg) for bg in backgrounds) < ratio and step < 50:
        step += 1
        candidate = mix(color, extreme, step / 50)
    return candidate


def derive(seeds=None):
    values = dict(DEFAULT_SEEDS)
    values.update({k: v for k, v in (seeds or {}).items() if k in SEEDS and v})
    primary, secondary, page, text = (normalize(values[k]) for k in SEEDS)

    light = is_light(page)
    ink_extreme = BLACK if light else WHITE
    surface_extreme = WHITE if light else BLACK
    card = mix(page, WHITE, 0.7) if light else mix(page, BLACK, 0.2)
    surfaces = (page, card)

    ink = _push(text, surfaces, TEXT_RATIO, ink_extreme)
    muted = _push(mix(ink, page, 0.4), surfaces, TEXT_RATIO, ink_extreme)
    link = _push(primary, surfaces, TEXT_RATIO, ink_extreme)
    control_border = _push(mix(ink, page, 0.55), surfaces, UI_RATIO, ink_extreme)

    if contrast(ink, primary) >= TEXT_RATIO:
        on_primary = ink
    elif contrast(WHITE, primary) >= contrast(BLACK, primary):
        on_primary = WHITE
    else:
        on_primary = BLACK

    secondary_surface = _push(secondary, (ink,), TEXT_RATIO, surface_extreme)
    accent = _push(mix(secondary_surface, card, 0.5), (ink,), TEXT_RATIO, surface_extreme)
    active_bg = _push(mix(primary, card, 0.78), (ink,), TEXT_RATIO, surface_extreme)

    return {
        "primary": primary,
        "on-primary": on_primary,
        "link": link,
        "page": page,
        "card": card,
        "secondary": secondary_surface,
        "accent": accent,
        "active-bg": active_bg,
        "active-text": ink,
        "ink": ink,
        "muted": muted,
        "control-border": control_border,
    }


def audit(tokens):
    failures = []
    for fg, bg, ratio in PAIRS:
        value = contrast(tokens[fg], tokens[bg])
        if value < ratio:
            failures.append((fg, bg, round(value, 2), ratio))
    return failures


def adjustments(seeds):
    values = dict(DEFAULT_SEEDS)
    values.update({k: v for k, v in (seeds or {}).items() if k in SEEDS and v})
    seeds = {k: normalize(values[k]) for k in SEEDS}
    tokens = derive(seeds)
    found = []
    for seed, token, against in (
        ("text", "ink", "page"),
        ("primary", "link", "card"),
        ("secondary", "secondary", "ink"),
    ):
        if tokens[token] != seeds[seed]:
            found.append(
                {
                    "seed": seed,
                    "token": token,
                    "against": against,
                    "ratio": round(contrast(seeds[seed], tokens[against]), 2),
                    "value": tokens[token],
                }
            )
    return found


def scss_variables(tokens):
    return "".join(f"${'ohb-' + name}: {tokens[name]};\n" for name in TOKENS)


def css_variables(tokens):
    lines = []
    for name in TOKENS:
        lines.append(f"--ohb-{name}: {tokens[name]};")
        lines.append(f"--ohb-{name}-rgb: {rgb_triplet(tokens[name])};")
    return lines
