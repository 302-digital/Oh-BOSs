import random
import re

from odoo.addons.ohb_brand.models import brand_tokens
from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_open


@tagged("post_install", "-at_install")
class TestBrandTokens(TransactionCase):
    def test_contrast_reference_values(self):
        self.assertAlmostEqual(brand_tokens.contrast("#000000", "#ffffff"), 21.0, places=2)
        self.assertAlmostEqual(brand_tokens.contrast("#777777", "#777777"), 1.0, places=2)

    def test_default_palette_passes_audit_without_adjustments(self):
        tokens = brand_tokens.derive(brand_tokens.DEFAULT_SEEDS)
        self.assertEqual(brand_tokens.audit(tokens), [])
        self.assertEqual(brand_tokens.adjustments(brand_tokens.DEFAULT_SEEDS), [])
        self.assertEqual(set(tokens), set(brand_tokens.TOKENS))

    def test_static_defaults_match_derived_defaults(self):
        with file_open("ohb_brand/static/src/scss/palette.scss") as f:
            text = f.read()
        found = dict(re.findall(r"^\$ohb-([a-z-]+): (#[0-9a-f]{6}) !default;$", text, re.M))
        self.assertEqual(found, brand_tokens.derive(brand_tokens.DEFAULT_SEEDS))

    def test_hostile_seeds_keep_contrast(self):
        hostile = [
            {
                "primary": "#ffff00",
                "secondary": "#ffffff",
                "background": "#ffffff",
                "text": "#eeeeee",
            },
            {
                "primary": "#000000",
                "secondary": "#000000",
                "background": "#000000",
                "text": "#111111",
            },
            {
                "primary": "#777777",
                "secondary": "#777777",
                "background": "#777777",
                "text": "#777777",
            },
            {
                "primary": "#ff0000",
                "secondary": "#00ff00",
                "background": "#0000ff",
                "text": "#ff00ff",
            },
        ]
        rng = random.Random(42)  # noqa: S311
        hostile += [
            {seed: f"#{rng.randrange(1 << 24):06x}" for seed in brand_tokens.SEEDS}
            for _ in range(500)
        ]
        for seeds in hostile:
            with self.subTest(seeds=seeds):
                self.assertEqual(brand_tokens.audit(brand_tokens.derive(seeds)), [])

    def test_adjustments_reported_for_unreadable_seeds(self):
        seeds = {"text": "#dddddd", "background": "#ffffff", "secondary": "#ffffff"}
        found = brand_tokens.adjustments(seeds)
        self.assertEqual([item["seed"] for item in found], ["text"])
        self.assertLess(found[0]["ratio"], brand_tokens.TEXT_RATIO)
        self.assertEqual(found[0]["value"], brand_tokens.derive(seeds)["ink"])

    def test_adjusted_text_also_reports_secondary_it_pushes(self):
        seeds = {"text": "#dddddd", "background": "#ffffff", "secondary": "#e9edf2"}
        tokens = brand_tokens.derive(seeds)
        found = {item["seed"]: item for item in brand_tokens.adjustments(seeds)}
        self.assertEqual(set(found), {"text", "secondary"})
        self.assertEqual(found["secondary"]["value"], tokens["secondary"])
        self.assertLess(
            brand_tokens.contrast(seeds["secondary"], tokens["ink"]), brand_tokens.TEXT_RATIO
        )
        self.assertGreaterEqual(
            brand_tokens.contrast(tokens["secondary"], tokens["ink"]), brand_tokens.TEXT_RATIO
        )

    def test_bad_hex_rejected(self):
        for value in ("red", "#fff", "#12345g", "123456", "", None, "#1234567"):
            with self.subTest(value=value):
                self.assertFalse(brand_tokens.is_hex(value))
                with self.assertRaises(ValueError):
                    brand_tokens.normalize(value)
        self.assertEqual(brand_tokens.normalize("#AbCdEf"), "#abcdef")

    def test_css_and_scss_output(self):
        tokens = brand_tokens.derive(brand_tokens.DEFAULT_SEEDS)
        css = brand_tokens.css_variables(tokens)
        self.assertIn(f"--ohb-primary: {tokens['primary']};", css)
        self.assertIn("--ohb-on-primary-rgb: 255, 255, 255;", css)
        self.assertIn(f"$ohb-link: {tokens['link']};\n", brand_tokens.scss_variables(tokens))
