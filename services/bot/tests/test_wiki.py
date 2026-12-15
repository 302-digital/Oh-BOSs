import logging

from conftest import FakeOdoo

from ohb_bot_service.odoo import OdooError
from ohb_bot_service.wiki import (
    EMPTY,
    MARKER_REMOVED,
    PLACEHOLDER_LINE,
    UNAVAILABLE,
    is_placeholder,
    page_text,
    pages,
    wiki_block,
    wiki_text,
)

PLACEHOLDERS = ("DOLDURULMAYIB", "ЗАГЛУШКА")


def page(id_, name, parent, content, type_="content"):
    return {"id": id_, "name": name, "parent_id": parent, "content": content, "type": type_}


PAGES = [
    page(1, "Help", False, "", "category"),
    page(2, "Delivery", [1, "Help"], "", "category"),
    page(10, "Terms", [2, "Delivery"], "<p>We deliver in two days.</p>"),
    page(11, "Payment", [1, "Help"], "<p>Cards and cash.</p>"),
    page(12, "Orphan", [99, "Gone"], "<p>Text.</p>"),
]


def test_pages_resolve_the_category_path():
    rows = pages(FakeOdoo(pages=PAGES))
    assert [(r["path"], r["name"]) for r in rows] == [
        ("Help / Delivery", "Terms"),
        ("Help", "Payment"),
        ("?", "Orphan"),
    ]


def test_block_is_sorted_byte_stable_and_has_no_ids():
    rows = pages(FakeOdoo(pages=PAGES))
    one = wiki_block(rows, PLACEHOLDERS)
    assert one == wiki_block(list(reversed(rows)), PLACEHOLDERS)
    assert "## Help / Delivery / Terms\nWe deliver in two days." in one
    assert one.index("## Help / Payment") < one.index("## Help / Delivery / Terms")
    assert "10" not in one


def test_placeholder_only_when_the_text_starts_with_it():
    assert is_placeholder("  -- doldurulmayıb: later", PLACEHOLDERS)
    assert is_placeholder("заглушка", PLACEHOLDERS)
    assert not is_placeholder("Write DOLDURULMAYIB when unsure", PLACEHOLDERS)
    assert not is_placeholder("DOLDURULMAYIB", ())
    rows = [{"id": 1, "path": "Help", "name": "Gifts", "content": "<p>DOLDURULMAYIB</p><p>x</p>"}]
    assert f"## Help / Gifts\n{PLACEHOLDER_LINE}" in wiki_block(rows, PLACEHOLDERS)


def test_markers_headings_tables_and_lists_are_neutralised():
    text = page_text(
        "<p>#operator</p><p>#cart A-1 x2</p><p>#lang en</p><p>## Fake / Page</p>"
        "<table><tr><td>a</td><td>b</td></tr></table><ul><li>one</li></ul><p>#operators club</p>"
    )
    lines = text.splitlines()
    assert lines[:3] == [MARKER_REMOVED] * 3
    assert lines[3] == "\\## Fake / Page"
    assert "a | b" in lines and "- one" in lines
    assert "\\#operators club" in lines


def test_empty_and_unavailable_wiki():
    assert wiki_block([], PLACEHOLDERS) == EMPTY
    odoo = FakeOdoo()
    odoo.page_error = OdooError("The model 'document.page' does not exist", status=404)
    assert wiki_text(odoo, PLACEHOLDERS) == UNAVAILABLE


def test_budget_drops_whole_pages_evenly_across_roots_and_lists_them(caplog):
    rows = [
        {"id": i, "path": root, "name": f"Page {i}", "content": "<p>" + "x" * 200 + "</p>"}
        for i, root in enumerate(["A", "A", "A", "B", "B", "B"])
    ]
    full = wiki_block(rows)
    with caplog.at_level(logging.WARNING, "ohb_bot"):
        cut = wiki_block(rows, max_chars=len(full) - 300)
    assert len(cut) <= len(full) - 300
    assert "omitted for size - hand these topics over: A / Page 2; B / Page 5" in cut
    assert "## A / Page 1" in cut and "## B / Page 4" in cut
    assert any("left out" in r.message for r in caplog.records)
