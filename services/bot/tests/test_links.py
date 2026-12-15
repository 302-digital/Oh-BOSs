import pytest

from ohb_bot_service.catalog import Product
from ohb_bot_service.links import LinkPolicy, link_products, sanitize_links

HOST = "shop.example.test"
POLICY = LinkPolicy([HOST])


def product(name, url, **names):
    return Product(code=name[:3], names={"en_US": name, **names}, url=url)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("See [Cream](https://shop.example.test/p/1).", "See [Cream](https://shop.example.test/p/1)."),
        ("See [Cream](https://evil.example/p/1).", "See Cream."),
        ("See [Cream](javascript:alert(1)).", "See [Cream](javascript:alert(1))."),
        ("Go to https://evil.example/x.", "Go to ."),
        ("Go to https://shop.example.test/x.", "Go to https://shop.example.test/x."),
        ("[[A-1] Cream](https://shop.example.test/p)", "[Cream](https://shop.example.test/p)"),
        ("[[A-1]](https://evil.example/p)", "A-1"),
        ("[see https://evil.example/a](https://shop.example.test/p)", "[see https://evil.example/a](https://shop.example.test/p)"),
        ("http://SHOP.example.test/x", "http://SHOP.example.test/x"),
    ],
)
def test_sanitize_keeps_only_allowed_hosts(text, expected):
    assert sanitize_links(text, POLICY) == expected


def test_no_hosts_means_no_link_survives():
    text = "[Cream](https://shop.example.test/p) https://shop.example.test/q"
    assert sanitize_links(text, LinkPolicy([])) == "Cream "


def test_language_prefix_is_replaced_for_the_reply_language():
    to_ru = LinkPolicy([HOST], prefixes=["ru", "en"], prefix="ru")
    to_default = LinkPolicy([HOST], prefixes=["ru", "en"], prefix="")
    assert to_ru.link("https://shop.example.test/en/shop/a?x=1") == "https://shop.example.test/ru/shop/a?x=1"
    assert to_ru.link("https://shop.example.test/") == "https://shop.example.test/ru"
    assert to_default.link("https://shop.example.test/ru/shop/a") == "https://shop.example.test/shop/a"
    assert to_default.link("https://shop.example.test/rules") == "https://shop.example.test/rules"


PRODUCTS = [
    product("Aqua Glow Cream", "https://shop.example.test/p/aqua", ru_RU="Крем Aqua Glow"),
    product("Night Balm", "https://shop.example.test/p/night"),
    product("Night Balm Plus", "https://shop.example.test/p/plus"),
    product("Sun Shield", None),
    product("Rose Water", "https://evil.example/p/rose"),
    product("Day Gel", "http://shop.example.test/p/day"),
]


def test_first_full_mention_is_linked_case_insensitive_whole_words():
    text = "Try aqua glow cream today. Aqua Glow Cream again."
    assert link_products(text, PRODUCTS, POLICY) == (
        "Try [aqua glow cream](https://shop.example.test/p/aqua) today. Aqua Glow Cream again."
    )


def test_other_language_name_is_linked():
    text = "Крем Aqua Glow подойдет."
    assert link_products(text, PRODUCTS, POLICY).startswith(
        "[Крем Aqua Glow](https://shop.example.test/p/aqua)"
    )


def test_ambiguous_names_and_partial_words_stay_plain():
    assert link_products("Night Balm is nice", PRODUCTS, POLICY) == "Night Balm is nice"
    assert link_products("Night Balm Plus is nice", PRODUCTS, POLICY) == (
        "[Night Balm Plus](https://shop.example.test/p/plus) is nice"
    )
    assert link_products("Aqua Glow Creamy", PRODUCTS, POLICY) == "Aqua Glow Creamy"


def test_products_without_an_allowed_https_url_stay_plain():
    text = "Sun Shield, Rose Water and Day Gel."
    assert link_products(text, PRODUCTS, POLICY) == text


def test_already_linked_product_and_protected_text_are_untouched():
    text = "[Our cream](https://shop.example.test/p/aqua) or Aqua Glow Cream?"
    assert link_products(text, PRODUCTS, POLICY) == text
    text = "Look https://shop.example.test/p/Aqua-Glow-Cream\n#cart Aqua Glow Cream"
    assert link_products(text, PRODUCTS, POLICY) == text


def test_linked_text_survives_the_sanitizer():
    out = link_products("Night Balm Plus, please", PRODUCTS, POLICY)
    assert out == "[Night Balm Plus](https://shop.example.test/p/plus), please"
    assert sanitize_links(out, POLICY) == out
