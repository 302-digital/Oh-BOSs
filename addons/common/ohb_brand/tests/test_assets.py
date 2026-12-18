import re
import unittest

from odoo.addons.base.models.assetsbundle import AssetsBundle
from odoo.addons.ohb_brand.models import brand_tokens
from odoo.tests import TransactionCase, tagged

BUNDLE = "web._assets_primary_variables"
PALETTE = "/ohb_brand/static/src/scss/palette.scss"
MAPPING = "/ohb_brand/static/src/scss/primary_variables.scss"
WEB_VARIABLES = "/web/static/src/scss/primary_variables.scss"
HELPERS = ("web/static/src/scss/functions.scss", "web/static/src/scss/utils.scss")
PROBE = """
.ohb-probe {
    --probe-navbar-bg: #{$o-navbar-background};
    --probe-navbar-text: #{$o-navbar-entry-color};
    --probe-navbar-hover: #{$o-navbar-entry-bg--hover};
    --probe-navbar-active: #{$o-navbar-entry-bg--active};
}
"""
URL_RE = re.compile(r"^/_custom/ohb_brand/brand-[0-9a-f]{16}\.scss$")


@tagged("post_install", "-at_install")
class TestBrandAssets(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("base.main_company")
        cls.attachment = cls.env.ref("ohb_brand.brand_scss_attachment")
        cls.asset = cls.env.ref("ohb_brand.brand_scss_asset")
        cls.company._ohb_brand_refresh_assets()

    def _asset_paths(self, bundle=BUNDLE):
        IrAsset = self.env["ir.asset"]
        return IrAsset._get_asset_paths(bundle, IrAsset._get_asset_params())

    def test_generated_attachment_holds_current_tokens(self):
        expected = brand_tokens.scss_variables(self.company._ohb_brand_tokens())
        self.assertEqual(self.attachment.raw.decode(), expected)
        self.assertRegex(self.attachment.url, URL_RE)
        self.assertEqual(self.asset.path, self.attachment.url)
        self.assertEqual(self.asset.bundle, BUNDLE)
        self.assertEqual(self.asset.directive, "after")

    def test_order_of_primary_variables(self):
        paths = [item[0] for item in self._asset_paths()]
        generated = self.attachment.url
        for path in (PALETTE, generated, MAPPING, WEB_VARIABLES):
            self.assertIn(path, paths)
        self.assertEqual(paths.index(generated), paths.index(PALETTE) + 1)
        self.assertLess(paths.index(generated), paths.index(MAPPING))
        self.assertLess(paths.index(MAPPING), paths.index(WEB_VARIABLES))

    def test_palette_change_updates_attachment_and_bundle_version(self):
        old_url = self.attachment.url
        old_version = self.env["ir.qweb"]._get_asset_bundle("web.assets_backend", js=False)
        old_version = old_version.get_version("css")
        self.company.write({"ohb_brand_primary": "#123456"})
        self.assertNotEqual(self.attachment.url, old_url)
        self.assertRegex(self.attachment.url, URL_RE)
        self.assertEqual(self.asset.path, self.attachment.url)
        self.assertIn("$ohb-primary: #123456;\n", self.attachment.raw.decode())
        self.assertIn(self.attachment.url, [item[0] for item in self._asset_paths()])
        self.assertNotIn(old_url, [item[0] for item in self._asset_paths()])
        new_version = self.env["ir.qweb"]._get_asset_bundle("web.assets_backend", js=False)
        self.assertNotEqual(new_version.get_version("css"), old_version)

    def test_same_palette_keeps_url(self):
        url = self.attachment.url
        self.company._ohb_brand_refresh_assets()
        self.assertEqual(self.attachment.url, url)

    def _compile(self, overrides=""):
        try:
            import sass  # noqa: F401, PLC0415
        except ImportError:
            raise unittest.SkipTest("libsass is not installed") from None
        IrAsset = self.env["ir.asset"]
        installed = IrAsset._get_installed_addons_list()
        selected = [
            (path, full_path, modified, "")
            for name in HELPERS
            for path, full_path, modified in IrAsset._get_paths(name, installed)
        ]
        for item in self._asset_paths(BUNDLE):
            selected.append((item[0], item[1], item[3], ""))
            if item[0] == self.attachment.url and overrides:
                selected.append(("/ohb_brand/test/overrides.scss", None, None, overrides))
        for item in self._asset_paths("web._assets_secondary_variables"):
            selected.append((item[0], item[1], item[3], ""))
        selected += [
            (path, full_path, modified, "")
            for path, full_path, modified in IrAsset._get_paths(
                "ohb_brand/static/src/scss/tokens.scss", installed
            )
        ]
        selected.append(("/ohb_brand/test/probe.scss", None, None, PROBE))
        files = [
            {"url": path, "filename": full_path, "content": content, "last_modified": modified}
            for path, full_path, modified, content in selected
        ]
        bundle = AssetsBundle("ohb_brand.test", files, env=self.env, js=False)
        css = bundle.preprocess_css()
        self.assertEqual(bundle.css_errors, [])
        return css

    def assertProbe(self, css, name, value):
        self.assertRegex(css, rf"--probe-{name}:\s*{value};")

    def test_compiled_tokens_follow_palette(self):
        self.company.write({"ohb_brand_primary": "#123456"})
        css = self._compile()
        self.assertRegex(css, r"--ohb-primary-rgb:\s*18,\s*52,\s*86;")
        self.assertRegex(css, r"--ohb-primary:\s*#123456;")
        self.assertRegex(css, r"--ohb-on-primary:\s*#ffffff;")

    def test_compiled_navbar_uses_primary_by_default(self):
        self.company.write({"ohb_brand_primary": "#123456"})
        tokens = self.company._ohb_brand_tokens()
        css = self._compile()
        self.assertProbe(css, "navbar-bg", tokens["primary"])
        self.assertProbe(css, "navbar-text", tokens["on-primary"])

    def test_compiled_white_navbar_option(self):
        self.company.write({"ohb_brand_primary": "#123456"})
        tokens = self.company._ohb_brand_tokens()
        css = self._compile("$ohb-navbar-light: true;\n")
        self.assertProbe(css, "navbar-bg", tokens["card"])
        self.assertProbe(css, "navbar-text", tokens["ink"])
        self.assertProbe(css, "navbar-hover", tokens["secondary"])
        self.assertProbe(css, "navbar-active", tokens["active-bg"])
