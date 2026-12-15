import pytest

from ohb_bot_service.prompts import CART_MAX_LINES, CART_MAX_QTY, cart_line, parse_cart, parse_reply


@pytest.mark.parametrize(
    ("spec", "lines"),
    [
        ("A-1 x2, B-2", [["A-1", 2], ["B-2", 1]]),
        ("A-1 2; [B-2] *3", [["A-1", 2], ["B-2", 3]]),
        ("A-1 ×4", [["A-1", 4]]),
        ("A-1 х2", [["A-1", 2]]),
        ("SPF-X50", [["SPF-X50", 1]]),
        ("A-1, A-1 x2", [["A-1", 3]]),
        ("A-1 x99", [["A-1", CART_MAX_QTY]]),
        ("A-1 x0", [["A-1", 1]]),
        ("", None),
        (" , ;", None),
    ],
)
def test_cart_spec(spec, lines):
    assert parse_cart(spec) == lines


def test_cart_keeps_at_most_the_line_limit():
    spec = ", ".join(f"C{i}" for i in range(CART_MAX_LINES + 5))
    assert len(parse_cart(spec)) == CART_MAX_LINES


def test_plain_text_is_unchanged():
    r = parse_reply("Hello!\nHow can I help?")
    assert (r.text, r.cart, r.handover, r.lang, r.cart_marker) == (
        "Hello!\nHow can I help?",
        None,
        False,
        None,
        False,
    )


def test_all_markers_at_the_end_in_any_order():
    r = parse_reply("Your cart is ready.\n#lang ru\n#operator\n#cart A-1 x2")
    assert r.text == "Your cart is ready."
    assert r.cart == [["A-1", 2]] and r.handover and r.lang == "ru"


def test_lang_marker_first_line_and_case_and_region():
    r = parse_reply("#LANG: AZ\nSalam!")
    assert (r.text, r.lang) == ("Salam!", "az")
    assert parse_reply("Hi\n#lang en-GB").lang == "en_gb"


def test_markers_in_the_middle_are_removed_and_still_count():
    r = parse_reply("First part.\n#operator\nSecond part.\n#cart: A-1")
    assert r.text == "First part.\nSecond part."
    assert r.handover and r.cart == [["A-1", 1]]


def test_last_cart_marker_wins_and_an_empty_one_gives_no_cart():
    assert parse_reply("x\n#cart A-1\n#cart B-2").cart == [["B-2", 1]]
    r = parse_reply("x\n#cart")
    assert r.cart is None and r.cart_marker and r.text == "x"


def test_inline_mentions_are_not_markers():
    text = "Write #operator to reach a person, or use #cart later.\n#language is not a marker"
    r = parse_reply(text)
    assert r.text == text and not r.handover and r.cart is None and r.lang is None
    assert parse_reply("Hi\n#cartoon").text == "Hi\n#cartoon"


def test_bad_lang_marker_is_removed_but_ignored():
    r = parse_reply("Hi\n#lang 12345")
    assert r.text == "Hi" and r.lang is None


def test_only_markers_leaves_no_text():
    assert parse_reply("#operator\n#lang en").text == ""


def test_cart_line_formats_label_total_and_currency():
    cart = {"lines": [["A", 1]], "amount_total": 45, "currency": "AZN"}
    assert cart_line(cart, "Open", "total", "https://s/c") == "[Open](https://s/c) — total 45.00 AZN"
    assert cart_line(dict(cart, amount_total=None), "Open", "total", "https://s/c") == "[Open](https://s/c)"
    assert cart_line(dict(cart, lines=[]), "Open", "total", "https://s/c") is None
    assert cart_line(cart, "Open", "total", "") is None
