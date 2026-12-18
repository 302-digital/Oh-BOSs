import json
from unittest.mock import patch

from odoo import Command
from odoo.service.model import call_kw
from odoo.tests import TransactionCase, new_test_user, tagged

LANGUAGES = ("en_US", "ru_RU", "az_AZ")


@tagged("post_install", "-at_install")
class TestApplyAzerbaijan(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        main_company = cls.env.ref("base.main_company")
        cls.foreign_tax = cls.env["account.tax"].search(
            [("company_id", "=", main_company.id), ("type_tax_use", "=", "sale")], limit=1
        )
        cls.company = cls.env["res.company"].create({"name": "OHB Azerbaijan test"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.user = new_test_user(
            cls.env,
            login="ohb_az_internal",
            groups="base.group_user",
            company_id=cls.company.id,
            company_ids=[Command.set(cls.company.ids)],
        )
        cls.user.tz = False
        cls.existing_product = cls.env["product.template"].create(
            {"name": "Existing product", "taxes_id": [Command.set(cls.foreign_tax.ids)]}
        )
        cls.packs = cls.env["ohb.country.pack"]
        cls.packs.apply("az")

    def _company_counts(self):
        company_domain = [("company_id", "=", self.company.id)]
        return {
            "accounts": self.env["account.account"].search_count(
                self.env["account.account"]._check_company_domain(self.company)
            ),
            "taxes": self.env["account.tax"]
            .with_context(active_test=False)
            .search_count(company_domain),
            "journals": self.env["account.journal"].search_count(company_domain),
        }

    def _chart_ref(self, xmlid):
        return self.env["account.chart.template"].with_company(self.company).ref(xmlid)

    def test_company_configured(self):
        self.assertEqual(self.company.country_id, self.env.ref("base.az"))
        self.assertEqual(self.company.account_fiscal_country_id, self.env.ref("base.az"))
        self.assertEqual(self.company.currency_id.name, "AZN")
        self.assertTrue(self.company.currency_id.active)
        self.assertEqual(self.company.chart_template, "az")
        self.assertGreater(self._company_counts()["accounts"], 100)
        self.assertEqual(self.packs.applied(), "az")
        self.assertEqual(self.packs.applied(company=self.company), "az")

    def test_no_default_taxes(self):
        self.assertFalse(self.company.account_sale_tax_id)
        self.assertFalse(self.company.account_purchase_tax_id)

    def test_chart_taxes_present_and_active(self):
        sale = self._chart_ref("az_vat_sale_18")
        purchase = self._chart_ref("az_vat_purchase_18")
        self.assertEqual((sale.amount, sale.type_tax_use, sale.active), (18.0, "sale", True))
        self.assertEqual(
            (purchase.amount, purchase.type_tax_use, purchase.active), (18.0, "purchase", True)
        )
        taxes = (
            self.env["account.tax"]
            .with_context(active_test=False)
            .search([("company_id", "=", self.company.id)])
        )
        self.assertTrue(taxes)
        self.assertTrue(all(taxes.mapped("active")))

    def test_existing_product_keeps_only_foreign_taxes(self):
        self.assertEqual(self.existing_product.sudo().taxes_id, self.foreign_tax)

    def test_new_product_has_no_taxes(self):
        product = self.env["product.product"].create({"name": "New product", "list_price": 100.0})
        company_domain = self.env["account.tax"]._check_company_domain(self.company)
        self.assertFalse(product.taxes_id.filtered_domain(company_domain))
        self.assertFalse(product.supplier_taxes_id.filtered_domain(company_domain))

    def test_accounts_have_no_default_taxes(self):
        accounts = self.env["account.account"].search(
            self.env["account.account"]._check_company_domain(self.company)
        )
        self.assertTrue(self.company.income_account_id)
        self.assertFalse(self.company.income_account_id.tax_ids)
        self.assertFalse(self.company.expense_account_id.tax_ids)
        self.assertFalse(accounts.tax_ids)

    def test_customer_invoice_without_tax(self):
        product = self.env["product.product"].create({"name": "Sold product", "list_price": 100.0})
        customer = self.env["res.partner"].create(
            {"name": "Customer", "country_id": self.env.ref("base.az").id}
        )
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": customer.id,
                "invoice_line_ids": [
                    Command.create({"product_id": product.id, "quantity": 1, "price_unit": 100}),
                    Command.create({"name": "Service without product", "price_unit": 50}),
                ],
            }
        )
        self.assertFalse(invoice.invoice_line_ids.tax_ids)
        invoice.action_post()
        self.assertEqual(invoice.state, "posted")
        self.assertEqual(invoice.currency_id.name, "AZN")
        self.assertEqual(invoice.amount_tax, 0.0)
        self.assertEqual(invoice.amount_untaxed, 150.0)
        self.assertEqual(invoice.amount_total, invoice.amount_untaxed)

    def test_timezone(self):
        self.assertEqual(self.company.partner_id.tz, "Asia/Baku")
        self.assertEqual(self.user.tz, "Asia/Baku")
        self.assertEqual(self.env["res.partner"].create({"name": "New partner"}).tz, "Asia/Baku")
        new_user = new_test_user(
            self.env,
            login="ohb_az_new_user",
            groups="base.group_user",
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)],
        )
        self.assertEqual(new_user.tz, "Asia/Baku")

    def test_languages_and_translations(self):
        active = self.env["res.lang"].search([("code", "in", LANGUAGES)]).mapped("code")
        self.assertEqual(set(active), set(LANGUAGES))
        azerbaijan = self.env.ref("base.az")
        self.assertEqual(azerbaijan.with_context(lang="az_AZ").name, "Az\u0259rbaycan")
        self.assertEqual(
            azerbaijan.with_context(lang="ru_RU").name,
            "\u0410\u0437\u0435\u0440\u0431\u0430\u0439\u0434\u0436\u0430\u043d",
        )

    def test_phone_format(self):
        local_number = "050 123 45 67"
        customer = self.env["res.partner"].create(
            {"name": "Phone", "country_id": self.env.ref("base.az").id, "phone": local_number}
        )
        self.assertEqual(customer._phone_format(fname="phone"), "+994501234567")
        no_country = self.env["res.partner"].create({"name": "No country", "phone": local_number})
        self.assertEqual(no_country._phone_format(fname="phone"), "+994501234567")

    def test_second_apply_is_noop(self):
        before = self._company_counts()
        chart_class = type(self.env["account.chart.template"])
        with patch.object(chart_class, "try_loading", side_effect=AssertionError("chart reloaded")):
            self.packs.apply("az")
        self.assertEqual(self._company_counts(), before)
        self.assertFalse(self.company.account_sale_tax_id)
        self.assertFalse(self.company.account_purchase_tax_id)
        self.assertEqual(self.packs.applied(), "az")

    def test_rpc_apply_with_company_id(self):
        target = self.env["res.company"].create({"name": "OHB Azerbaijan RPC"})
        admin = self.env.ref("base.user_admin")
        admin.company_ids = [Command.link(target.id)]
        packs = self.env["ohb.country.pack"].with_user(admin)
        rpc_context = {"context": {"allowed_company_ids": [target.id]}}
        result = call_kw(packs, "apply", ["az", target.id], rpc_context)
        self.assertIs(result, True)
        self.assertEqual(call_kw(packs, "applied", [[target.id]], rpc_context), "az")
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertEqual(target.country_id, self.env.ref("base.az"))
        self.assertEqual(target.chart_template, "az")
        self.assertEqual(target.currency_id.name, "AZN")
        self.assertFalse(target.account_sale_tax_id)
        self.assertFalse(target.account_purchase_tax_id)
        target_packs = self.packs.with_context(allowed_company_ids=[target.id])
        self.assertEqual(target_packs.applied(target.id), "az")
