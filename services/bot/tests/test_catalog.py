import logging

import pytest
from conftest import FakeOdoo, catalog_data, catalog_product, context_doc

from ohb_bot_service.catalog import Attr, CatalogSource, Product, catalog_block, map_catalog
from ohb_bot_service.odoo import OdooError
from ohb_bot_service.profile import parse_context

ATTRS = [
    {
        "code": "light",
        "name": {"az_AZ": "isiq", "en_US": "light"},
        "type": "choice",
        "filterable": True,
        "values": [
            {"code": "sun", "name": {"az_AZ": "günəş", "en_US": "sun", "ru_RU": "sun"}},
            {"code": "shade", "name": {"az_AZ": "kölgə", "en_US": "shade"}},
        ],
    },
    {"code": "care", "name": {"en_US": "Care tips"}, "type": "text", "filterable": False, "values": []},
]


def garden_product(**over):
    return catalog_product(
        code="P-1",
        name={"az_AZ": "Fikus", "ru_RU": "Фикус", "en_US": "Ficus"},
        attributes=[
            {"code": "light", "type": "choice", "values": ["sun", "shade"], "text": None},
            {"code": "care", "type": "text", "values": [], "text": {"en_US": "Water weekly."}},
        ],
        **over,
    )


def ctx_with(fields=(), all_attributes=False, **over):
    doc = context_doc(**over)
    doc["profile"]["catalog"] = {"all_attributes": all_attributes, "fields": list(fields)}
    return parse_context(doc)


def test_ohb_catalog_read_is_mapped_with_profile_selected_attributes_and_labels():
    ctx = ctx_with([{"key": "light", "label": "light need", "in_header": True}])
    odoo = FakeOdoo(catalog=catalog_data([garden_product()], ATTRS))
    products = CatalogSource(odoo).read(ctx)
    assert odoo.called("ohb_catalog_read")[0]["langs"] == ["az_AZ", "ru_RU", "en_US"]
    p = products[0]
    assert p.code == "P-1" and p.available == 5.0 and p.price == 28.0
    assert p.url == "https://shop.example.test/shop/aqua-glow-cream-11"
    assert [a.label for a in p.header] == ["light need"]
    assert p.texts == ()
    block, _ = catalog_block(products, ctx)
    assert (
        "- [P-1] [az] Fikus [ru] Фикус [en] Ficus | Care / Face | 28.00 AZN"
        " | available: 5 | light need: [az] günəş, kölgə [ru] sun, shade"
        " [en] sun, shade | https://shop.example.test/shop/aqua-glow-cream-11"
    ) in block
    assert "Care tips" not in block and "Water weekly" not in block


def test_all_attributes_use_their_own_names_and_go_to_text_lines():
    ctx = ctx_with(all_attributes=True)
    products = CatalogSource(FakeOdoo(catalog=catalog_data([garden_product()], ATTRS))).read(ctx)
    block, _ = catalog_block(products, ctx)
    assert "  Care tips: Water weekly." in block
    assert "  isiq: [az] günəş" in block


def test_unknown_profile_keys_are_ignored_and_no_attribute_without_profile():
    ctx = ctx_with([{"key": "nope", "label": "nope"}])
    products = CatalogSource(FakeOdoo(catalog=catalog_data([garden_product()], ATTRS))).read(ctx)
    assert products[0].header == () and products[0].texts == ()


def test_identical_texts_are_printed_once():
    ctx = ctx_with()
    block, _ = catalog_block(CatalogSource(FakeOdoo()).read(ctx), ctx)
    assert "- [A-014] Aqua Glow Cream | Care / Face | 28.00 AZN | available: 5 |" in block


def test_only_the_shop_languages_are_printed():
    doc = context_doc()
    doc["shop"]["languages"] = doc["shop"]["languages"][:2]
    ctx = parse_context(doc)
    p = map_catalog(catalog_data([garden_product()], ATTRS), ctx)[0]
    block, _ = catalog_block([p], ctx)
    assert "[en]" not in block and "Ficus" not in block


def test_unknown_availability_is_not_printed_and_legend_explains_it():
    ctx = ctx_with()
    products = map_catalog(catalog_data([catalog_product(available_qty=None)]), ctx)
    assert products[0].available is None
    block, _ = catalog_block(products, ctx)
    assert "available:" not in block.splitlines()[1]
    assert "no available = stock unknown" in block


def test_relative_urls_are_joined_to_the_public_url_and_bad_ones_dropped():
    ctx = ctx_with()
    rows = [
        catalog_product(code="A", url="/shop/a"),
        catalog_product(code="B", url="ftp://x/y"),
        catalog_product(code="C", url="https://x y"),
        catalog_product(code="D", url=None),
    ]
    urls = [p.url for p in map_catalog(catalog_data(rows), ctx)]
    assert urls == ["https://shop.example.test/shop/a", None, None, None]


def test_demo_flag_and_empty_catalog():
    ctx = ctx_with()
    block, _ = catalog_block(map_catalog(catalog_data([catalog_product(is_demo=True)]), ctx), ctx)
    assert "| [DEMO] |" in block
    block, info = catalog_block([], ctx)
    assert "catalog is empty" in block and info == {"compact": 0, "dropped": 0}


def test_block_is_sorted_and_byte_stable_across_input_order():
    ctx = ctx_with()
    rows = [catalog_product(code=c, name={"az_AZ": n}) for c, n in (("2", "b"), ("1", "a"), ("3", "c"))]
    one = catalog_block(map_catalog(catalog_data(rows), ctx), ctx)[0]
    two = catalog_block(map_catalog(catalog_data(list(reversed(rows))), ctx), ctx)[0]
    assert one == two
    assert one.index("[1] a") < one.index("[2] b") < one.index("[3] c")


def _texty(n):
    return Product(
        code=f"C{n:02d}",
        names={"az_AZ": f"Product {n:02d}"},
        price=1.0,
        texts=(Attr("description", {"az_AZ": "x" * 100}),),
    )


def test_budget_first_compacts_then_drops_the_sorted_tail():
    ctx = ctx_with()
    products = [_texty(n) for n in range(10)]
    full, info = catalog_block(products, ctx)
    assert info == {"compact": 0, "dropped": 0}
    compact, info = catalog_block(products, ctx, max_chars=len(full) - 50)
    assert info["dropped"] == 0 and info["compact"] >= 1
    assert len(compact) <= len(full) - 50
    assert "Product 09" in compact
    legend = full.splitlines()[0]
    tiny, info = catalog_block(products, ctx, max_chars=len(legend) + 120)
    assert info["dropped"] > 0 and len(tiny) <= len(legend) + 120
    assert "Product 00" in tiny and "Product 09" not in tiny


def test_paging_stops_at_the_limit_and_logs_once(caplog):
    ctx = ctx_with()
    rows = [catalog_product(code=f"K{i:03d}", id=i) for i in range(450)]
    odoo = FakeOdoo(catalog=catalog_data(rows))
    source = CatalogSource(odoo, limit=420)
    with caplog.at_level(logging.WARNING, "ohb_bot"):
        assert len(source.read(ctx)) == 420
        source.read(ctx)
    pages = [(c["limit"], c["offset"]) for c in odoo.called("ohb_catalog_read")][:3]
    assert pages == [(200, 0), (200, 200), (20, 400)]
    assert sum("420 of 450" in r.message for r in caplog.records) == 1


def test_missing_method_falls_back_to_standard_fields_and_is_remembered_then_rechecked():
    ctx = ctx_with()
    standard = [
        {
            "id": 5,
            "name": {"az_AZ": "Krem", "ru_RU": "Крем", "en_US": "Cream"},
            "default_code": "S-1",
            "list_price": 9.5,
            "categ_id": [1, "All"],
            "description_sale": "Soft.",
            "sale_ok": True,
        },
        {"id": 6, "name": {"en_US": "Hidden"}, "default_code": False, "list_price": 1, "sale_ok": False},
    ]
    now = [0.0]
    odoo = FakeOdoo(standard=standard)
    odoo.catalog = None
    source = CatalogSource(odoo, recheck_seconds=60, clock=lambda: now[0])
    products = source.read(ctx)
    assert source.mode == "standard"
    assert [p.code for p in products] == ["S-1"]
    p = products[0]
    assert p.available is None and p.url is None and p.currency == "AZN"
    assert p.names == {"az_AZ": "Krem", "ru_RU": "Крем", "en_US": "Cream"}
    block, _ = catalog_block(products, ctx)
    assert "  description: Soft." in block and "| All |" in block
    source.read(ctx)
    assert len(odoo.called("ohb_catalog_read")) == 1
    now[0] = 61.0
    odoo.catalog = catalog_data()
    assert source.read(ctx)[0].code == "A-014"
    assert source.mode == "catalog"


def test_other_odoo_errors_are_not_mistaken_for_a_missing_method():
    class Broken(FakeOdoo):
        def call(self, model, method, ids=None, context=None, **kw):
            raise OdooError("Access Denied", status=403, name="odoo.exceptions.AccessError")

    source = CatalogSource(Broken())
    with pytest.raises(OdooError):
        source.read(ctx_with())
    assert source.mode == "catalog"
