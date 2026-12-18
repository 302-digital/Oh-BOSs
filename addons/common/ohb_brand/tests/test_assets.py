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

    def test_compiled_tokens_follow_palette(self):
        try:
            import sass  # noqa: F401, PLC0415
        except ImportError:
            raise unittest.SkipTest("libsass is not installed") from None
        self.company.write({"ohb_brand_primary": "#123456"})
        IrAsset = self.env["ir.asset"]
        installed = IrAsset._get_installed_addons_list()
        selected = [
            (path, full_path, modified)
            for name in HELPERS
            for path, full_path, modified in IrAsset._get_paths(name, installed)
        ]
        for bundle_name in (BUNDLE, "web._assets_secondary_variables"):
            selected += [(item[0], item[1], item[3]) for item in self._asset_paths(bundle_name)]
        selected += IrAsset._get_paths("ohb_brand/static/src/scss/tokens.scss", installed)
        files = [
            {"url": path, "filename": full_path, "content": "", "last_modified": modified}
            for path, full_path, modified in selected
        ]
        bundle = AssetsBundle("ohb_brand.test", files, env=self.env, js=False)
        css = bundle.preprocess_css()
        self.assertEqual(bundle.css_errors, [])
        self.assertRegex(css, r"--ohb-primary-rgb:\s*18,\s*52,\s*86;")
        self.assertRegex(css, r"--ohb-primary:\s*#123456;")
        self.assertRegex(css, r"--ohb-on-primary:\s*#ffffff;")
