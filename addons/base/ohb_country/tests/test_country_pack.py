from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

VALID = {
    "country": "az",
    "chart_template": "generic_coa",
    "currency": "AZN",
    "language": "az_AZ",
    "timezone": "Asia/Baku",
}


@tagged("post_install", "-at_install")
class TestCountryPack(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.packs = cls.env["ohb.country.pack"]

    def _mock_packs(self, packs):
        return patch.object(type(self.packs), "_pack_manifests", return_value=packs)

    def test_available_contains_azerbaijan(self):
        result = self.packs.available()
        keys = {
            "module",
            "country_code",
            "country_id",
            "country_name",
            "currency",
            "language",
            "timezone",
            "phone_code",
            "installed",
        }
        for pack in result:
            self.assertEqual(set(pack), keys)
        names = [pack["country_name"] for pack in result]
        self.assertEqual(names, sorted(names))
        az = next(pack for pack in result if pack["module"] == "ohb_country_az")
        self.assertEqual(az["country_code"], "az")
        self.assertEqual(az["country_id"], self.env.ref("base.az").id)
        self.assertEqual(az["currency"], "AZN")
        self.assertEqual(az["language"], "az_AZ")
        self.assertEqual(az["timezone"], "Asia/Baku")
        self.assertEqual(az["phone_code"], 994)
        installed = self.env["ir.module.module"].search(
            [("name", "=", "ohb_country_az"), ("state", "=", "installed")]
        )
        self.assertEqual(az["installed"], bool(installed))

    def test_available_sorted_by_country_name(self):
        georgia = dict(VALID, country="ge", currency="GEL", language="ka_GE")
        with self._mock_packs({"ohb_country_zz_ge": georgia, "ohb_country_zz_az": VALID}):
            result = self.packs.available()
        self.assertEqual([p["module"] for p in result], ["ohb_country_zz_az", "ohb_country_zz_ge"])
        self.assertEqual(result[1]["phone_code"], self.env.ref("base.ge").phone_code)
        self.assertFalse(result[0]["installed"])
        self.assertFalse(result[1]["installed"])

    def test_descriptor_validation(self):
        broken = {
            "not a dict": ["az"],
            "missing key": {k: v for k, v in VALID.items() if k != "timezone"},
            "unknown key": dict(VALID, sale_tax="x"),
            "empty value": dict(VALID, currency=""),
            "wrong type": dict(VALID, language=1),
            "upper-case country": dict(VALID, country="AZ"),
            "unknown country": dict(VALID, country="qq"),
            "unknown timezone": dict(VALID, timezone="Mars/Olympus"),
            "unknown currency": dict(VALID, currency="QQQ"),
            "unknown language": dict(VALID, language="qq_QQ"),
        }
        for case, descriptor in broken.items():
            with self.subTest(case=case), self._mock_packs({"ohb_country_zz": descriptor}):
                with self.assertRaisesRegex(UserError, "ohb_country_zz"):
                    self.packs.available()

    def test_apply_unknown_code(self):
        with self._mock_packs({"ohb_country_zz": VALID}):
            with self.assertRaisesRegex(UserError, "No country pack"):
                self.packs.apply("qq")

    def test_apply_duplicate_code(self):
        with self._mock_packs({"ohb_country_zz_a": VALID, "ohb_country_zz_b": VALID}):
            with self.assertRaisesRegex(UserError, "Several country packs"):
                self.packs.apply("az")

    def test_apply_pack_not_installed(self):
        company = self.env["res.company"].create({"name": "OHB pack not installed"})
        with self._mock_packs({"ohb_country_zz_missing": VALID}):
            with self.assertRaisesRegex(UserError, "not installed"):
                self.packs.apply("az", company=company)
        self.assertFalse(company.chart_template)

    def test_apply_refused_with_journal_items(self):
        company = self.env.company
        journal = self.env["account.journal"].search(
            [("company_id", "=", company.id), ("type", "=", "general")], limit=1
        )
        account = self.env["account.account"].search(
            [
                *self.env["account.account"]._check_company_domain(company),
                ("account_type", "in", ("asset_current", "expense")),
            ],
            limit=1,
        )
        if not journal or not account:
            self.skipTest("the main company has no chart of accounts")
        self.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": journal.id,
                "line_ids": [
                    Command.create({"account_id": account.id, "debit": 1.0}),
                    Command.create({"account_id": account.id, "credit": 1.0}),
                ],
            }
        )
        other_country = "ge" if company.country_id.code == "AZ" else "az"
        descriptor = dict(VALID, country=other_country)
        chart_before = company.chart_template
        with self._mock_packs({"ohb_country": descriptor}):
            with self.assertRaisesRegex(UserError, "journal items"):
                self.packs.apply(other_country, company=company)
        self.assertEqual(company.chart_template, chart_before)

    def test_applied_false_for_unconfigured_company(self):
        company = self.env["res.company"].create({"name": "OHB unconfigured"})
        self.assertFalse(self.packs.applied(company=company))

    def test_system_rights_required(self):
        user = new_test_user(self.env, login="ohb_country_plain_user", groups="base.group_user")
        packs = self.packs.with_user(user)
        with self.assertRaises(AccessError):
            packs.available()
        with self.assertRaises(AccessError):
            packs.apply("az")
        with self.assertRaises(AccessError):
            packs.applied()
