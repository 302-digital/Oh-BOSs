from unittest.mock import patch

from odoo.tests import freeze_time, tagged

from .common import ALL_CONVERTED, MANAGER_GROUPS, SalesScreenCase

NOTHING_UNCONVERTED = {"order_count": 0, "cart_count": 0, "currencies": []}
RU_ORDERS_FEW = "\u0437\u0430\u043a\u0430\u0437\u0430"
RU_NO_RATE = "\u0431\u0435\u0437 \u043a\u0443\u0440\u0441\u0430"
RU_OPEN_CART = (
    "\u043e\u0442\u043a\u0440\u044b\u0442\u0430\u044f \u043a\u043e\u0440\u0437\u0438\u043d\u0430"
)
RU_CART = "\u043a\u043e\u0440\u0437\u0438\u043d\u0430"
RU_NOT_INCLUDED = (
    "\u0412 \u0441\u0443\u043c\u043c\u044b \u043d\u0435 \u0432\u043e\u0448\u043b\u0438"
)
RU_RATE_TO = "\u041a\u0443\u0440\u0441 \u043a"
RU_NOT_SET = "\u043d\u0435 \u0437\u0430\u0434\u0430\u043d"


@tagged("post_install", "-at_install")
@freeze_time("2026-12-15 08:00:00")
class TestCurrency(SalesScreenCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.usd = cls.env.ref("base.USD")
        cls.eur = cls.env.ref("base.EUR")
        (cls.usd | cls.eur).active = True
        cls.env["res.currency.rate"].search(
            [("currency_id", "in", (cls.azn | cls.usd | cls.eur).ids)]
        ).unlink()
        cls.source = cls.env["utm.source"].create({"name": "Screen Currency Source"})

    def _rate(self, currency, date, rate, company=None):
        return self.env["res.currency.rate"].create(
            {
                "name": date,
                "rate": rate,
                "currency_id": currency.id,
                "company_id": company.id if company else False,
            }
        )

    def _pricelist(self, currency, company=None):
        return self.env["product.pricelist"].create(
            {
                "name": f"Screen {currency.name}",
                "currency_id": currency.id,
                "company_id": (company or self.company).id,
            }
        )

    def _switched_shop(self):
        company = self._create_company("Screen Switched Shop", self.usd, "Asia/Baku")
        manager = self._create_user("screen_switched_manager", MANAGER_GROUPS, company)
        partner = self.env["res.partner"].create({"name": "Switched Customer"})
        product = self._product("Switched Product", company=company)

        def order(qty, price, date, state="sale"):
            return self._order(
                [(product, qty, price)],
                date=date,
                state=state,
                company=company,
                partner=partner,
                pricelist_id=False,
            )

        old = order(1, 10.0, "2026-12-05 10:00:00")
        old |= order(2, 15.0, "2026-12-10 10:00:00")
        old |= order(1, 5.0, "2026-12-10 11:00:00")
        old |= order(1, 7.0, "2026-12-06 10:00:00", state="draft")
        self.env.flush_all()
        company.currency_id = self.azn
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(company.currency_id, self.azn)
        self.assertEqual(old.currency_id, self.usd)
        self.assertEqual(old.mapped("currency_rate"), [1.0] * 4)
        return company, manager, product, order

    def test_order_date_rate_is_used(self):
        self._rate(self.usd, "2026-12-01", 0.5, self.company)
        self._rate(self.usd, "2026-12-08", 0.25, self.company)
        usd_list = self._pricelist(self.usd)
        product = self._product("Currency Product")
        vals = {"pricelist_id": usd_list.id, "source_id": self.source.id}
        self._order([(product, 1, 5.0)], date="2026-12-10 10:00:00", source_id=self.source.id)
        early = self._order([(product, 1, 10.0)], date="2026-12-05 10:00:00", **vals)
        late = self._order([(product, 1, 10.0)], date="2026-12-10 10:00:00", **vals)
        self._order([(product, 1, 3.0)], date="2026-12-05 10:00:00", state="draft", **vals)
        self._order([(product, 1, 1.0)], date="2026-12-10 10:00:00", state="draft", **vals)
        self.assertEqual((early | late).currency_id, self.usd)

        data = self._figures("30d")
        self.assertEqual(data["currency"]["id"], self.azn.id)
        self.assertEqual(
            {key: bucket["amount"] for key, bucket in data["revenue"].items()},
            {"today": 0.0, "7d": 45.0, "30d": 65.0},
        )
        self.assertEqual(data["orders"]["count"], 3)
        self.assertEqual(data["orders"]["revenue"], 65.0)
        self.assertEqual(data["orders"]["average"], 21.67)
        self.assertEqual((data["carts"]["count"], data["carts"]["amount"]), (2, 10.0))
        self.assertEqual(
            [(row["qty"], row["revenue"]) for row in data["top_products"]], [(3.0, 65.0)]
        )
        self.assertEqual(
            [(row["source_id"], row["count"], row["revenue"]) for row in data["sources"]],
            [(self.source.id, 3, 65.0)],
        )
        self.assertEqual(data["unconverted"], NOTHING_UNCONVERTED)
        sections = [*data["revenue"].values(), data["orders"], data["carts"]]
        for section in sections + data["top_products"] + data["sources"]:
            self.assertEqual({key: section[key] for key in ALL_CONVERTED}, ALL_CONVERTED)

    def test_rate_lookup_matches_odoo(self):
        product = self._product("Lookup Product")
        self._order(
            [(product, 1, 10.0)],
            date="2026-12-05 10:00:00",
            pricelist_id=self._pricelist(self.usd).id,
        )
        other_company = self._create_company("Screen Rate Shop", self.azn)

        def orders():
            return self._figures("30d")["orders"]

        self._rate(self.azn, "2026-12-01", 2.0, other_company)
        self._rate(self.usd, "2026-12-01", 0.1, other_company)
        self.assertEqual((orders()["revenue"], orders()["unconverted_count"]), (0.0, 1))
        self._rate(self.usd, "2026-12-01", 0.25)
        self.assertEqual((orders()["revenue"], orders()["unconverted_count"]), (40.0, 0))
        self._rate(self.usd, "2026-12-10", 0.5, self.company)
        self.assertEqual(orders()["revenue"], 40.0)
        self._rate(self.usd, "2026-11-01", 0.2, self.company)
        self.assertEqual(orders()["revenue"], 50.0)
        self._rate(self.azn, "2026-12-01", 2.0, self.company)
        self.assertEqual(orders()["revenue"], 100.0)

    def test_rate_only_after_order_date(self):
        self._rate(self.usd, "2026-12-14", 0.5, self.company)
        self._rate(self.usd, "2026-12-15", 0.25, self.company)
        self._order(
            [(self._product("Late Rate Product"), 1, 10.0)],
            date="2026-12-05 10:00:00",
            pricelist_id=self._pricelist(self.usd).id,
        )
        data = self._figures("30d")
        self.assertEqual(data["orders"]["revenue"], 20.0)
        self.assertEqual(data["unconverted"], NOTHING_UNCONVERTED)

    def test_branch_uses_root_company_rate(self):
        branch = self.env["res.company"].create(
            {"name": "Screen Branch", "parent_id": self.company.id}
        )
        manager = self._create_user("screen_branch_manager", MANAGER_GROUPS, branch)
        self._rate(self.usd, "2026-12-01", 0.5, self.company)
        self._order(
            [(self._product("Branch Product", company=branch), 1, 10.0)],
            date="2026-12-10 10:00:00",
            company=branch,
            partner=self.env["res.partner"].create({"name": "Branch Customer"}),
            pricelist_id=self._pricelist(self.usd, company=branch).id,
        )
        data = self._figures("30d", user=manager)
        self.assertEqual(data["company"]["id"], branch.id)
        self.assertEqual(data["orders"]["revenue"], 20.0)
        self.assertEqual(data["unconverted"], NOTHING_UNCONVERTED)

    def test_one_conversion_per_currency_and_date(self):
        self._rate(self.usd, "2026-12-01", 0.5, self.company)
        usd_list = self._pricelist(self.usd)
        product = self._product("Grouped Product")
        for date in ("2026-12-05 10:00:00", "2026-12-05 11:00:00", "2026-12-10 10:00:00"):
            self._order([(product, 1, 10.0)], date=date, pricelist_id=usd_list.id)
        Currency = type(self.env["res.currency"])
        convert = Currency._convert
        calls = []

        def counted(currency, *args, **kwargs):
            calls.append(currency)
            return convert(currency, *args, **kwargs)

        with patch.object(Currency, "_convert", counted):
            data = self._figures("30d")
        self.assertEqual(data["orders"]["revenue"], 60.0)
        self.assertEqual(calls, [self.usd, self.usd])

    def test_company_currency_switched_with_rate(self):
        company, manager, product, order = self._switched_shop()
        self._rate(self.usd, "2026-12-01", 0.5, company)
        self._rate(self.usd, "2026-12-08", 0.25, company)
        self.assertEqual(order(1, 4.0, "2026-12-11 10:00:00").currency_id, self.azn)

        data = self._figures("30d", user=manager)
        self.assertEqual(data["currency"]["name"], "AZN")
        naive = 10.0 + 30.0 + 5.0 + 4.0
        self.assertNotEqual(data["orders"]["revenue"], naive)
        self.assertEqual(data["orders"]["revenue"], 20.0 + 120.0 + 20.0 + 4.0)
        self.assertEqual(data["orders"]["average"], 41.0)
        self.assertEqual(data["revenue"]["7d"]["amount"], 144.0)
        self.assertEqual(data["revenue"]["30d"]["amount"], 164.0)
        self.assertEqual((data["carts"]["count"], data["carts"]["amount"]), (1, 14.0))
        self.assertEqual(
            [(r["product_id"], r["qty"], r["revenue"]) for r in data["top_products"]],
            [(product.id, 5.0, 164.0)],
        )
        self.assertEqual([(r["count"], r["revenue"]) for r in data["sources"]], [(4, 164.0)])
        self.assertEqual(data["unconverted"], NOTHING_UNCONVERTED)

    def test_company_currency_switched_without_rate(self):
        company, manager, product, order = self._switched_shop()
        order(1, 4.0, "2026-12-11 10:00:00")
        order(1, 8.0, "2026-12-01 10:00:00")
        order(1, 9.0, "2026-12-11 10:00:00", state="draft")

        data = self._figures("30d", user=manager)
        marker = {
            "unconverted_count": 3,
            "unconverted_count_label": "3 orders without exchange rate",
        }
        self.assertEqual(
            data["revenue"],
            {
                "today": {
                    "amount": 0.0,
                    "order_count": 0,
                    "order_count_label": "0 orders",
                    **ALL_CONVERTED,
                },
                "7d": {
                    "amount": 4.0,
                    "order_count": 3,
                    "order_count_label": "3 orders",
                    "unconverted_count": 2,
                    "unconverted_count_label": "2 orders without exchange rate",
                },
                "30d": {
                    "amount": 12.0,
                    "order_count": 5,
                    "order_count_label": "5 orders",
                    **marker,
                },
            },
        )
        self.assertEqual(
            data["orders"],
            {
                "count": 5,
                "revenue": 12.0,
                "average": 6.0,
                "domain": data["orders"]["domain"],
                **marker,
            },
        )
        self.assertEqual(
            data["carts"],
            {
                "count": 2,
                "amount": 9.0,
                "domain": data["carts"]["domain"],
                "unconverted_count": 1,
                "unconverted_count_label": "1 cart without exchange rate",
            },
        )
        top = data["top_products"]
        self.assertEqual(
            [(r["product_id"], r["qty"], r["revenue"]) for r in top], [(product.id, 6.0, 12.0)]
        )
        self.assertEqual({key: top[0][key] for key in marker}, marker)
        sources = data["sources"]
        self.assertEqual([(r["count"], r["revenue"]) for r in sources], [(5, 12.0)])
        self.assertEqual({key: sources[0][key] for key in marker}, marker)
        self.assertEqual(
            data["unconverted"],
            {
                "order_count": 3,
                "cart_count": 1,
                "currencies": [
                    {
                        "currency": "USD",
                        "order_count": 3,
                        "cart_count": 1,
                        "amount": 52.0,
                        "label": "Amounts do not include 3 orders, 1 open cart in USD: "
                        "no exchange rate to AZN is set.",
                    }
                ],
            },
        )

        today = self._figures("today", user=manager)["unconverted"]
        self.assertEqual((today["order_count"], today["cart_count"]), (0, 1))
        self.assertEqual(
            [(row["amount"], row["label"]) for row in today["currencies"]],
            [
                (
                    7.0,
                    "Amounts do not include 1 open cart in USD: no exchange rate to AZN is set.",
                )
            ],
        )

        self.env["res.lang"]._activate_lang("ru_RU")
        russian = (
            self.env["ohb.sales.screen"]
            .with_user(manager)
            .with_context(lang="ru_RU")
            .get_figures("30d")
        )
        self.assertEqual(
            russian["unconverted"]["currencies"][0]["label"],
            f"{RU_NOT_INCLUDED}: 3 {RU_ORDERS_FEW}, 1 {RU_OPEN_CART} \u0432 USD. "
            f"{RU_RATE_TO} AZN {RU_NOT_SET}.",
        )
        self.assertEqual(
            russian["orders"]["unconverted_count_label"], f"3 {RU_ORDERS_FEW} {RU_NO_RATE}"
        )
        self.assertEqual(russian["carts"]["unconverted_count_label"], f"1 {RU_CART} {RU_NO_RATE}")

    def test_nothing_convertible(self):
        product = self._product("Foreign Product")
        discount = self._product("Foreign Discount")
        date = "2026-12-10 10:00:00"
        eur_list, usd_list = self._pricelist(self.eur), self._pricelist(self.usd)
        self._order([(product, 1, 20.0)], date=date, pricelist_id=usd_list.id)
        self._order([(product, 2, 10.0), (discount, 1, -20.0)], date=date, pricelist_id=eur_list.id)

        data = self._figures("30d")
        self.assertEqual(
            (data["orders"]["count"], data["orders"]["revenue"], data["orders"]["average"]),
            (2, 0.0, 0.0),
        )
        self.assertEqual(
            {r["product_id"]: (r["qty"], r["revenue"]) for r in data["top_products"]},
            {product.id: (3.0, 0.0), discount.id: (1.0, 0.0)},
        )
        self.assertEqual(
            [
                (r["currency"], r["order_count"], r["amount"], r["label"])
                for r in data["unconverted"]["currencies"]
            ],
            [
                (
                    name,
                    1,
                    amount,
                    f"Amounts do not include 1 order in {name}: no exchange rate to AZN is set.",
                )
                for name, amount in (("EUR", 0.0), ("USD", 20.0))
            ],
        )

        self._rate(self.eur, "2026-12-01", 0.5, self.company)
        data = self._figures("30d")
        self.assertEqual(
            {r["product_id"]: r["revenue"] for r in data["top_products"]},
            {product.id: 40.0, discount.id: -40.0},
        )
        self.assertEqual((data["orders"]["revenue"], data["orders"]["average"]), (0.0, 0.0))
        self.assertEqual([r["currency"] for r in data["unconverted"]["currencies"]], ["USD"])
