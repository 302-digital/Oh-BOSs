from odoo import Command
from odoo.tests import TransactionCase, new_test_user

MANAGER_GROUPS = "base.group_user,sales_team.group_sale_manager"
ALL_CONVERTED = {"unconverted_count": 0, "unconverted_count_label": ""}


class SalesScreenCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.azn = cls.env.ref("base.AZN")
        cls.azn.active = True
        cls.company = cls._create_company("Screen Test Shop", cls.azn, "Asia/Baku")
        cls.manager = cls._create_user("screen_manager", MANAGER_GROUPS, cls.company)
        cls.customer = cls.env["res.partner"].create(
            {"name": "Screen Customer", "company_id": cls.company.id}
        )
        cls.env["product.product"].search(
            [("company_id", "=", False), ("is_storable", "=", True)]
        ).active = False

    @classmethod
    def _create_company(cls, name, currency, tz=False):
        company = cls.env["res.company"].create({"name": name, "currency_id": currency.id})
        company.partner_id.tz = tz
        return company

    @classmethod
    def _create_user(cls, login, groups, company, companies=None, **vals):
        companies = companies or company
        return new_test_user(
            cls.env,
            login=login,
            groups=groups,
            company_id=company.id,
            company_ids=[Command.set(companies.ids)],
            **vals,
        )

    def _product(self, name, company=None, **vals):
        values = {
            "name": name,
            "type": "consu",
            "is_storable": True,
            "sale_ok": True,
            "list_price": 10.0,
            "company_id": (company or self.company).id,
            "taxes_id": [Command.clear()],
        }
        values.update(vals)
        return self.env["product.product"].create(values)

    def _lead(self, name, company=None, **vals):
        values = {
            "name": name,
            "company_id": (company or self.company).id,
            "user_id": False,
            "team_id": False,
        }
        values.update(vals)
        return self.env["crm.lead"].create(values)

    def _order(self, lines, date=None, state="sale", company=None, partner=None, **vals):
        company = company or self.company
        values = {
            "partner_id": (partner or self.customer).id,
            "company_id": company.id,
            "order_line": [
                Command.create(
                    {
                        "product_id": product.id,
                        "product_uom_qty": qty,
                        "price_unit": price,
                        "tax_ids": [Command.clear()],
                    }
                )
                for product, qty, price in lines
            ],
        }
        values.update(vals)
        order = self.env["sale.order"].with_company(company).create(values)
        if state in ("sale", "cancel"):
            order.action_confirm()
        if state == "cancel":
            order._action_cancel()
        if state == "sent":
            order.state = "sent"
        if date:
            order.date_order = date
        return order

    def _figures(self, period="30d", user=None):
        return self.env["ohb.sales.screen"].with_user(user or self.manager).get_figures(period)

    def _search(self, model, domain, user=None, **context):
        records = self.env[model].with_user(user or self.manager).with_context(**context)
        return records.search(domain)
