import base64
from contextlib import contextmanager
from unittest.mock import patch

from odoo.addons.ohb_brand.models import brand_tokens
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

BRAND_COMPANY_FIELDS = {
    "logo",
    "ohb_brand_name",
    "ohb_brand_icon",
    "ohb_brand_navbar_logo",
    "ohb_brand_primary",
    "ohb_brand_secondary",
    "ohb_brand_background",
    "ohb_brand_text",
}
PIXEL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4//8/AAX+Av4N70a4AAAAAElFTkSuQmCC"
)


@tagged("post_install", "-at_install")
class TestBrandPalette(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("base.main_company")
        cls.neutral = cls.env.ref("ohb_brand.palette_neutral")
        Palette = cls.env["ohb.brand.palette"]
        cls.niche = Palette.create(
            {
                "name": "Niche",
                "primary_color": "#7a1f5c",
                "secondary_color": "#f3e6ee",
                "background_color": "#fbf7f9",
                "text_color": "#2b1a24",
            }
        )
        cls.other = Palette.create(
            {
                "name": "Other",
                "primary_color": "#1f6f50",
                "secondary_color": "#e3f1ea",
                "background_color": "#f6faf8",
                "text_color": "#18261f",
            }
        )
        cls.company.write({"ohb_brand_customized": False})

    def assertSeeds(self, palette):
        self.assertEqual(self.company._ohb_brand_seeds(), palette._ohb_seeds())

    def test_neutral_preset_matches_defaults(self):
        self.assertEqual(self.neutral._ohb_seeds(), brand_tokens.DEFAULT_SEEDS)

    def test_starting_palette_applies_while_not_customized(self):
        self.env["res.company"]._ohb_brand_apply_starting_palette(self.niche.id)
        self.assertSeeds(self.niche)
        self.assertFalse(self.company.ohb_brand_customized)
        self.assertEqual(self.company.ohb_brand_starting_palette_id, self.niche)

    def test_starting_palette_accepts_a_record(self):
        self.env["res.company"]._ohb_brand_apply_starting_palette(self.other)
        self.assertSeeds(self.other)

    def test_owner_change_blocks_later_starting_palette(self):
        self.env["res.company"]._ohb_brand_apply_starting_palette(self.niche.id)
        self.company.write({"ohb_brand_primary": "#AA0000"})
        self.assertTrue(self.company.ohb_brand_customized)
        self.assertEqual(self.company.ohb_brand_primary, "#aa0000")
        self.env["res.company"]._ohb_brand_apply_starting_palette(self.other.id)
        self.assertEqual(self.company.ohb_brand_primary, "#aa0000")
        self.assertEqual(self.company.ohb_brand_secondary, self.niche.secondary_color)
        self.assertEqual(self.company.ohb_brand_starting_palette_id, self.niche)

    def test_unchanged_write_does_not_mark_customized(self):
        self.company.write({"ohb_brand_primary": self.company.ohb_brand_primary})
        self.assertFalse(self.company.ohb_brand_customized)

    def test_explicit_apply_overrides_and_marks_customized(self):
        self.company.write({"ohb_brand_primary": "#aa0000"})
        self.company.ohb_brand_apply_palette(self.other)
        self.assertSeeds(self.other)
        self.assertTrue(self.company.ohb_brand_customized)

    def test_reset_returns_to_neutral_and_stays_customized(self):
        self.env["res.company"]._ohb_brand_apply_starting_palette(self.niche.id)
        self.company.write({"ohb_brand_text": "#000000"})
        self.assertEqual(self.company._ohb_brand_reset_palette(), self.neutral)
        self.company.ohb_brand_reset()
        self.assertSeeds(self.neutral)
        self.assertTrue(self.company.ohb_brand_customized)
        self.env["res.company"]._ohb_brand_apply_starting_palette(self.other.id)
        self.assertSeeds(self.neutral)

    def test_settings_reset_button(self):
        self.company.write({"ohb_brand_primary": "#aa0000"})
        settings = self.env["res.config.settings"].create({})
        action = settings.action_ohb_brand_reset()
        self.assertEqual(action, {"type": "ir.actions.client", "tag": "reload"})
        self.assertSeeds(self.neutral)

    def test_settings_edit_main_company_from_another_company(self):
        second = self.env["res.company"].create({"name": "Second shop company"})
        Settings = self.env["res.config.settings"].with_company(second)
        self.assertEqual(Settings.env.company, second)
        settings = Settings.create({"ohb_brand_primary": "#123456", "ohb_brand_name": "Main"})
        self.assertEqual(settings.company_id, second)
        self.assertEqual(settings.ohb_brand_company_id, self.company)
        self.assertEqual(self.company.ohb_brand_primary, "#123456")
        self.assertEqual(self.company.ohb_brand_name, "Main")
        self.assertEqual(second.ohb_brand_primary, brand_tokens.DEFAULT_SEEDS["primary"])
        self.assertFalse(second.ohb_brand_name)
        second.write({"ohb_brand_text": "#000000"})
        settings.action_ohb_brand_reset()
        self.assertSeeds(self.neutral)
        self.assertEqual(second.ohb_brand_text, "#000000")
        fresh = Settings.create({})
        self.assertEqual(fresh.ohb_brand_primary, self.neutral.primary_color)

    @contextmanager
    def _company_writes(self):
        calls = []
        ResCompany = type(self.env["res.company"])
        original = ResCompany.write

        def spy(records, vals):
            calls.append((records, set(vals)))
            return original(records, vals)

        with patch.object(ResCompany, "write", spy):
            yield calls

    def _client_values(self):
        company = self.company
        return {
            "ohb_brand_company_id": company.id,
            "ohb_brand_name": company.ohb_brand_name,
            "ohb_brand_logo": company.logo.decode() if company.logo else False,
            "ohb_brand_icon": company.ohb_brand_icon.decode() if company.ohb_brand_icon else False,
            "ohb_brand_navbar_logo": company.ohb_brand_navbar_logo,
            "ohb_brand_primary": company.ohb_brand_primary,
            "ohb_brand_secondary": company.ohb_brand_secondary,
            "ohb_brand_background": company.ohb_brand_background,
            "ohb_brand_text": company.ohb_brand_text,
        }

    def _brand_writes(self, calls):
        return [
            fields_written & BRAND_COMPANY_FIELDS
            for records, fields_written in calls
            if self.company in records and fields_written & BRAND_COMPANY_FIELDS
        ]

    def test_saving_unchanged_settings_does_not_write_brand(self):
        self.company.write(
            {
                "ohb_brand_name": "Unchanged",
                "logo": base64.b64encode(PIXEL_PNG),
                "ohb_brand_icon": base64.b64encode(PIXEL_PNG),
            }
        )
        values = self._client_values()
        with self._company_writes() as calls:
            settings = self.env["res.config.settings"].create(values)
            settings.execute()
        self.assertEqual(self._brand_writes(calls), [])
        self.assertEqual(settings.ohb_brand_company_id, self.company)

    def test_saving_settings_without_company_id_does_not_write_brand(self):
        values = self._client_values()
        del values["ohb_brand_company_id"]
        with self._company_writes() as calls:
            self.env["res.config.settings"].create(values)
        self.assertEqual(self._brand_writes(calls), [])

    def test_saving_changed_colour_writes_only_that_colour(self):
        values = dict(self._client_values(), ohb_brand_primary="#123456")
        with self._company_writes() as calls:
            settings = self.env["res.config.settings"].create(values)
            settings.execute()
        self.assertEqual(self._brand_writes(calls), [{"ohb_brand_primary"}])
        self.assertEqual(self.company.ohb_brand_primary, "#123456")
        self.assertTrue(self.company.ohb_brand_customized)

    def test_foreign_company_id_still_edits_main_company(self):
        second = self.env["res.company"].create({"name": "Foreign company"})
        values = dict(
            self._client_values(), ohb_brand_company_id=second.id, ohb_brand_primary="#654321"
        )
        settings = self.env["res.config.settings"].create(values)
        self.assertEqual(settings.ohb_brand_company_id, self.company)
        self.assertEqual(self.company.ohb_brand_primary, "#654321")
        self.assertEqual(second.ohb_brand_primary, brand_tokens.DEFAULT_SEEDS["primary"])
        settings.write({"ohb_brand_company_id": second.id})
        self.assertEqual(settings.ohb_brand_company_id, self.company)

    def test_create_normalises_colours(self):
        company = self.env["res.company"].create(
            {"name": "Upper case colours", "ohb_brand_primary": " #AABBCC "}
        )
        self.assertEqual(company.ohb_brand_primary, "#aabbcc")

    def test_write_does_not_change_caller_values(self):
        vals = {"ohb_brand_primary": "#AABBCC"}
        self.company.write(vals)
        self.assertEqual(vals, {"ohb_brand_primary": "#AABBCC"})
        self.assertEqual(self.company.ohb_brand_primary, "#aabbcc")

    def test_settings_preset_fills_colours(self):
        settings = self.env["res.config.settings"].new(
            {"company_id": self.company.id, "ohb_brand_company_id": self.company.id}
        )
        settings.ohb_brand_palette_id = self.other
        settings._onchange_ohb_brand_palette_id()
        self.assertEqual(settings.ohb_brand_primary, self.other.primary_color)
        self.assertEqual(settings.ohb_brand_text, self.other.text_color)

    def test_preview_does_not_save(self):
        before = self.company._ohb_brand_seeds()
        result = self.env["res.company"].ohb_brand_preview(
            {"primary": "#123456", "text": "#dddddd", "background": "#FFFFFF", "bogus": "x"}
        )
        self.assertEqual(set(result["tokens"]), set(brand_tokens.TOKENS))
        self.assertEqual(result["tokens"]["primary"], "#123456")
        self.assertEqual(result["tokens"]["page"], "#ffffff")
        self.assertEqual(result["css"], brand_tokens.css_variables(result["tokens"]))
        self.assertIn("--ohb-primary: #123456;", result["css"])
        self.assertIn("--ohb-primary-rgb: 18, 52, 86;", result["css"])
        self.assertEqual(brand_tokens.audit(result["tokens"]), [])
        self.assertTrue(result["warnings"])
        self.assertEqual(self.company._ohb_brand_seeds(), before)

    def test_preview_ignores_invalid_seeds(self):
        result = self.env["res.company"].ohb_brand_preview({"primary": "red", "text": None})
        self.assertEqual(result["tokens"], brand_tokens.derive(brand_tokens.DEFAULT_SEEDS))
        self.assertEqual(result["warnings"], [])

    def test_contrast_warnings_in_settings(self):
        settings = self.env["res.config.settings"].new(
            {"company_id": self.company.id, "ohb_brand_company_id": self.company.id}
        )
        settings.ohb_brand_background = "#ffffff"
        settings.ohb_brand_text = "#eeeeee"
        self.assertTrue(settings.ohb_brand_contrast_warnings)
        settings.ohb_brand_text = "#111111"
        settings.ohb_brand_secondary = "#ffffff"
        settings.ohb_brand_primary = "#3d5a80"
        self.assertFalse(settings.ohb_brand_contrast_warnings)

    def test_invalid_palette_colour_rejected(self):
        with self.assertRaises(ValidationError):
            self.env["ohb.brand.palette"].create({"name": "Bad", "primary_color": "#fff"})

    def test_invalid_company_colour_rejected(self):
        with self.assertRaises(ValidationError):
            self.company.write({"ohb_brand_primary": "red"})
