from unittest.mock import patch

from odoo import Command
from odoo.tests import freeze_time, tagged

from .common import MANAGER_GROUPS, SalesScreenCase

NOW = "2026-12-15 08:00:00"
TOP_KEYS = {
    "version",
    "company",
    "currency",
    "timezone",
    "period",
    "revenue",
    "orders",
    "carts",
    "top_products",
    "sources",
    "funnel",
    "stock",
}


@tagged("post_install", "-at_install")
@freeze_time(NOW)
class TestFigures(SalesScreenCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.screen_class = type(cls.env["ohb.sales.screen"])
        cls.other_company = cls._create_company("Screen Other Shop", cls.env.ref("base.USD"))
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )

    def _set_qty(self, product, qty):
        if qty:
            self.env["stock.quant"]._update_available_quantity(
                product, self.warehouse.lot_stock_id, qty
            )

    def test_day_boundary_in_shop_timezone(self):
        product = self._product("Boundary Product")
        dates = {
            "before_midnight": ("2026-12-14 19:59:00", 10.0),
            "after_midnight": ("2026-12-14 20:01:00", 20.0),
            "before_7d": ("2026-12-08 19:59:59", 40.0),
            "start_7d": ("2026-12-08 20:00:00", 80.0),
            "before_30d": ("2026-11-15 19:59:59", 160.0),
            "start_30d": ("2026-11-15 20:00:00", 320.0),
            "tomorrow": ("2026-12-15 20:00:00", 640.0),
        }
        orders = {
            key: self._order([(product, 1, price)], date=date)
            for key, (date, price) in dates.items()
        }

        data = self._figures("30d")
        self.assertEqual(data["timezone"], "Asia/Baku")
        self.assertEqual(
            data["revenue"],
            {
                "today": {"amount": 20.0, "order_count": 1},
                "7d": {"amount": 110.0, "order_count": 3},
                "30d": {"amount": 470.0, "order_count": 5},
            },
        )
        self.assertEqual(
            data["period"],
            {"key": "30d", "days": 30, "date_from": "2026-11-16", "date_to": "2026-12-15"},
        )
        expected = [orders[k] for k in ("before_midnight", "after_midnight", "before_7d")]
        expected += [orders["start_7d"], orders["start_30d"]]
        self.assertEqual(
            self._search("sale.order", data["orders"]["domain"]),
            self.env["sale.order"].union(*expected),
        )

        week = self._figures("7d")
        self.assertEqual(week["revenue"], data["revenue"])
        self.assertEqual(
            week["period"],
            {"key": "7d", "days": 7, "date_from": "2026-12-09", "date_to": "2026-12-15"},
        )
        self.assertEqual((week["orders"]["count"], week["orders"]["revenue"]), (3, 110.0))
        self.assertEqual(
            self._search("sale.order", week["orders"]["domain"]),
            orders["before_midnight"] | orders["after_midnight"] | orders["start_7d"],
        )

        today = self._figures("today")
        self.assertEqual(
            today["period"],
            {"key": "today", "days": 1, "date_from": "2026-12-15", "date_to": "2026-12-15"},
        )
        self.assertEqual(today["orders"]["count"], 1)
        self.assertEqual(
            self._search("sale.order", today["orders"]["domain"]), orders["after_midnight"]
        )

    def test_timezone_fallback_chain(self):
        product = self._product("Timezone Product")
        self._order([(product, 1, 20.0)], date="2026-12-14 20:01:00")
        self.manager.tz = "Asia/Tokyo"
        self.assertEqual(self._figures("today")["timezone"], "Asia/Baku")

        self.company.partner_id.tz = False
        data = self._figures("today")
        self.assertEqual(data["timezone"], "Asia/Tokyo")
        self.assertEqual(data["revenue"]["today"]["order_count"], 1)

        self.manager.tz = False
        data = self._figures("today")
        self.assertEqual(data["timezone"], "UTC")
        self.assertEqual(data["revenue"]["today"]["order_count"], 0)
        self.assertEqual(data["period"]["date_from"], "2026-12-15")

    def test_company_currency_and_conversion(self):
        usd = self.env.ref("base.USD")
        usd.active = True
        Rate = self.env["res.currency.rate"]
        Rate.create(
            {
                "name": "2026-12-01",
                "rate": 0.5,
                "currency_id": usd.id,
                "company_id": self.company.id,
            }
        )
        Rate.create(
            {
                "name": "2026-12-01",
                "rate": 1.0,
                "currency_id": self.azn.id,
                "company_id": self.company.id,
            }
        )
        pricelist = self.env["product.pricelist"].create(
            {"name": "Screen USD", "currency_id": usd.id, "company_id": self.company.id}
        )
        product = self._product("Currency Product")
        local = self._order([(product, 1, 5.0)], date="2026-12-10 10:00:00")
        foreign = self._order(
            [(product, 1, 10.0)], date="2026-12-10 10:00:00", pricelist_id=pricelist.id
        )
        self.assertEqual(local.currency_id, self.azn)
        self.assertEqual(foreign.currency_id, usd)

        data = self._figures("30d")
        self.assertEqual(
            data["currency"],
            {
                "id": self.azn.id,
                "name": "AZN",
                "symbol": self.azn.symbol,
                "position": self.azn.position,
                "decimal_places": self.azn.decimal_places,
            },
        )
        self.assertEqual(data["revenue"]["30d"], {"amount": 25.0, "order_count": 2})
        self.assertEqual(data["orders"]["revenue"], 25.0)
        self.assertEqual(data["orders"]["average"], 12.5)
        self.assertEqual(data["top_products"][0]["revenue"], 25.0)

    def test_orders_and_open_carts(self):
        product = self._product("Cart Product")
        sold = self._order([(product, 1, 30.0)], date="2026-12-10 10:00:00")
        self._order([(product, 1, 100.0)], date="2026-12-10 10:00:00", state="cancel")
        draft = self._order([(product, 2, 7.0)], date="2026-12-10 10:00:00", state="draft")
        sent = self._order([(product, 1, 5.0)], date="2026-12-10 10:00:00", state="sent")
        old_cart = self._order([(product, 1, 11.0)], date="2026-09-01 10:00:00", state="draft")
        self._order([], state="draft")
        public_user = self._create_user("screen_public", "base.group_public", self.company)
        public_user.active = False
        self._order([(product, 1, 50.0)], state="draft", partner=public_user.partner_id)
        other_product = self._product("Other Cart Product", company=self.other_company)
        other_partner = self.env["res.partner"].create({"name": "Other Customer"})
        self._order(
            [(other_product, 1, 70.0)],
            state="draft",
            company=self.other_company,
            partner=other_partner,
        )

        data = self._figures("30d")
        self.assertEqual(data["revenue"]["30d"], {"amount": 30.0, "order_count": 1})
        self.assertEqual(
            data["orders"],
            {
                "count": 1,
                "revenue": 30.0,
                "average": 30.0,
                "domain": data["orders"]["domain"],
            },
        )
        self.assertEqual(self._search("sale.order", data["orders"]["domain"]), sold)
        self.assertEqual((data["carts"]["count"], data["carts"]["amount"]), (3, 30.0))
        self.assertEqual(
            self._search("sale.order", data["carts"]["domain"]), draft | sent | old_cart
        )

    def test_top_products_and_sources(self):
        dozen = self.env.ref("uom.product_uom_dozen")
        dozen.active = True
        products = [self._product(f"Top Product {i}") for i in range(9)]
        date = "2026-12-12 10:00:00"
        lines = [(products[i], 1, 100.0 - i * 10) for i in range(1, 9)]
        first = self._order(lines, state="draft")
        first.order_line = [
            Command.create({"display_type": "line_section", "name": "Section"}),
            Command.create({"display_type": "line_note", "name": "Note"}),
        ]
        first.action_confirm()
        first.date_order = date
        second = self._order([], state="draft")
        second.order_line = [
            Command.create(
                {
                    "product_id": products[0].id,
                    "product_uom_qty": 2,
                    "product_uom_id": dozen.id,
                    "price_unit": 120.0,
                    "tax_ids": [Command.clear()],
                }
            )
        ]
        second.action_confirm()
        second.date_order = date

        data = self._figures("30d")
        top = data["top_products"]
        self.assertEqual(len(top), 8)
        self.assertEqual([row["product_id"] for row in top], [p.id for p in products[:8]])
        self.assertEqual(
            (top[0]["qty"], top[0]["uom"], top[0]["revenue"]),
            (24.0, products[0].uom_id.name, 240.0),
        )
        self.assertEqual((top[1]["qty"], top[1]["revenue"]), (1.0, 90.0))
        self.assertEqual(self._search("sale.order", top[0]["domain"]), second)
        self.assertEqual(self._search("sale.order", top[1]["domain"]), first)

        Source = self.env["utm.source"]
        own, from_lead = Source.create({"name": "Screen Own"}), Source.create({"name": "Lead Src"})
        lead = self._lead("Sourced", source_id=from_lead.id)
        bare_lead = self._lead("Bare")
        product = products[8]
        by_own = self._order([(product, 1, 1.0)], date=date, source_id=own.id)
        by_own_wins = self._order([(product, 1, 2.0)], date=date, opportunity_id=lead.id)
        by_own_wins.source_id = own
        by_lead = self._order([(product, 1, 4.0)], date=date, opportunity_id=lead.id)
        by_lead.source_id = False
        no_lead_source = self._order([(product, 1, 8.0)], date=date, opportunity_id=bare_lead.id)
        no_lead_source.source_id = False
        (first | second).source_id = False

        data = self._figures("30d")
        rows = {row["source_id"]: row for row in data["sources"]}
        self.assertEqual(set(rows), {own.id, from_lead.id, False})
        self.assertEqual((rows[own.id]["count"], rows[own.id]["revenue"]), (2, 3.0))
        self.assertEqual((rows[from_lead.id]["count"], rows[from_lead.id]["revenue"]), (1, 4.0))
        self.assertEqual((rows[False]["count"], rows[False]["name"]), (3, "No source"))
        self.assertEqual(rows[False]["revenue"], 440.0 + 240.0 + 8.0)
        self.assertEqual(data["sources"][0]["source_id"], False)
        expected = {
            own.id: by_own | by_own_wins,
            from_lead.id: by_lead,
            False: first | second | no_lead_source,
        }
        for source_id, row in rows.items():
            self.assertEqual(self._search("sale.order", row["domain"]), expected[source_id])

    def test_funnel_default_unavailable(self):
        self._lead("Lead")
        self.assertEqual(self._figures("30d")["funnel"], {"available": False, "steps": []})

    def _dated_lead(self, name, created, source, company=None):
        lead = self._lead(name, company=company, source_id=source.id)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE crm_lead SET create_date = %s WHERE id = %s", (created, lead.id)
        )
        lead.invalidate_recordset(["create_date"])
        return lead

    def test_funnel_with_hook(self):
        bot = self.env["utm.source"].create({"name": "Screen Bot"})
        web = self.env["utm.source"].create({"name": "Screen Web"})
        product = self._product("Funnel Product")
        inside = "2026-12-10 10:00:00"
        won = self._dated_lead("Won", inside, bot)
        lost = self._dated_lead("Lost", inside, bot)
        cancelled = self._dated_lead("Cancelled", inside, bot)
        self._dated_lead("Old", "2026-11-01 10:00:00", bot)
        self._dated_lead("Web", inside, web)
        other = self._dated_lead("Other company", inside, bot, company=self.other_company)
        self._order([(product, 1, 10.0)], opportunity_id=won.id)
        self._order([(product, 1, 10.0)], state="draft", opportunity_id=lost.id)
        self._order([(product, 1, 10.0)], state="cancel", opportunity_id=cancelled.id)
        other_partner = self.env["res.partner"].create({"name": "Other Funnel Customer"})
        other_product = self._product("Other Funnel Product", company=self.other_company)
        self._order(
            [(other_product, 1, 10.0)],
            company=self.other_company,
            partner=other_partner,
            opportunity_id=other.id,
        )
        lost.action_set_lost()

        def lead_domain(screen, company):
            return [("source_id", "=", bot.id)]

        with patch.object(self.screen_class, "_funnel_lead_domain", lead_domain):
            funnel = self._figures("30d")["funnel"]
        self.assertTrue(funnel["available"])
        self.assertEqual(
            [(s["key"], s["count"], s["percent"]) for s in funnel["steps"]],
            [
                ("dialogs", 3, 100.0),
                ("leads", 3, 100.0),
                ("carts", 2, 66.7),
                ("orders", 1, 33.3),
            ],
        )
        expected = {
            "dialogs": won | lost | cancelled,
            "leads": won | lost | cancelled,
            "carts": won | lost,
            "orders": won,
        }
        for step in funnel["steps"]:
            self.assertEqual(
                self._search("crm.lead", step["domain"], active_test=False), expected[step["key"]]
            )

        def dialog_count(screen, company, start, end, leads):
            return 6

        with (
            patch.object(self.screen_class, "_funnel_lead_domain", lead_domain),
            patch.object(self.screen_class, "_funnel_dialog_count", dialog_count),
        ):
            steps = self._figures("30d")["funnel"]["steps"]
        self.assertEqual(
            [(s["key"], s["count"], s["percent"]) for s in steps],
            [
                ("dialogs", 6, 100.0),
                ("leads", 3, 50.0),
                ("carts", 2, 33.3),
                ("orders", 1, 16.7),
            ],
        )
        self.assertIs(steps[0]["domain"], False)

    def test_low_stock(self):
        empty = self._product("Stock Zero")
        two = self._product("Stock Two")
        three = self._product("Stock Three")
        four = self._product("Stock Four")
        for product, qty in ((two, 2), (three, 3), (four, 4)):
            self._set_qty(product, qty)
        self._product("Stock Consumable", is_storable=False)
        self._product("Stock Not Sold", sale_ok=False)
        self._product("Stock Archived", active=False)
        self._product("Stock Other Company", company=self.other_company)

        stock = self._figures("30d")["stock"]
        self.assertEqual(
            [(r["product_id"], r["qty"], r["level"]) for r in stock["rows"]],
            [(empty.id, 0.0, "out"), (two.id, 2.0, "low"), (three.id, 3.0, "low")],
        )
        self.assertEqual(stock["rows"][1]["template_id"], two.product_tmpl_id.id)
        self.assertEqual(stock["rows"][1]["uom"], two.uom_id.name)
        self.assertEqual(
            (stock["low_limit"], stock["total"], stock["out_count"], stock["low_count"]),
            (3.0, 4, 1, 2),
        )

        with patch.object(self.screen_class, "_low_stock_limit", lambda screen: 4.0):
            stock = self._figures("30d")["stock"]
        self.assertEqual(
            [r["product_id"] for r in stock["rows"]], [empty.id, two.id, three.id, four.id]
        )
        self.assertEqual((stock["low_limit"], stock["low_count"]), (4.0, 3))

    def test_empty_company(self):
        company = self._create_company("Screen Empty Shop", self.azn)
        manager = self._create_user("screen_empty_manager", MANAGER_GROUPS, company)
        data = self._figures("today", user=manager)
        self.assertEqual(set(data), TOP_KEYS)
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["company"], {"id": company.id, "name": "Screen Empty Shop"})
        zero = {"amount": 0.0, "order_count": 0}
        self.assertEqual(data["revenue"], {"today": zero, "7d": zero, "30d": zero})
        self.assertEqual(
            (data["orders"]["count"], data["orders"]["revenue"], data["orders"]["average"]),
            (0, 0.0, 0.0),
        )
        self.assertEqual((data["carts"]["count"], data["carts"]["amount"]), (0, 0.0))
        self.assertEqual(data["top_products"], [])
        self.assertEqual(data["sources"], [])
        self.assertEqual(data["funnel"], {"available": False, "steps": []})
        self.assertEqual(
            data["stock"],
            {"low_limit": 3.0, "total": 0, "out_count": 0, "low_count": 0, "rows": []},
        )
