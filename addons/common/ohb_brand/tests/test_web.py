import base64
import io
from contextlib import contextmanager
from unittest.mock import Mock, patch

from lxml import etree
from odoo.addons.ohb_brand.controllers import main as brand_controllers
from odoo.addons.ohb_brand.controllers.webmanifest import OhbWebManifest
from odoo.addons.ohb_brand.models.ir_http import IrHttp as OhbIrHttp
from odoo.exceptions import ValidationError
from odoo.http import _request_stack
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger
from odoo.tools.misc import file_open
from PIL import Image


@contextmanager
def mocked_request(env):
    request = Mock()
    request.env = env
    request.make_response = lambda data, headers=None: {"data": data, "headers": dict(headers)}
    _request_stack.push(request)
    try:
        yield request
    finally:
        _request_stack.pop()


def png(size, color=(200, 30, 90)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8">'
    b'<rect width="8" height="8"/></svg>'
)
WEBP = base64.b64decode("UklGRh4AAABXRUJQVlA4TBEAAAAvB8ABAAdQjyJXq/+BiOh/AAA=")


def default_mark(size):
    with file_open(f"ohb_brand/static/img/mark-{size}.png", "rb") as f:
        return f.read()


@tagged("post_install", "-at_install")
class TestBrandWeb(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("base.main_company")
        cls.company.write({"ohb_brand_name": "Test Shop", "ohb_brand_icon": False})

    def _patched_super(self, method_name, value):
        mro = type(self.env["ir.http"]).__mro__
        following = mro[mro.index(OhbIrHttp) + 1 :]
        parent = next(cls for cls in following if method_name in vars(cls))
        return patch.object(parent, method_name, return_value=value)

    def test_webmanifest(self):
        tokens = self.company._ohb_brand_tokens()
        with mocked_request(self.env):
            manifest = OhbWebManifest()._get_webmanifest()
        self.assertEqual(manifest["name"], "Test Shop")
        self.assertEqual(manifest["short_name"], "Test Shop")
        self.assertEqual(manifest["theme_color"], tokens["primary"])
        self.assertEqual(manifest["background_color"], tokens["page"])
        self.assertEqual(manifest["start_url"], "/odoo")
        self.assertEqual([icon["sizes"] for icon in manifest["icons"]], ["192x192", "512x512"])
        for icon in manifest["icons"]:
            self.assertTrue(icon["src"].startswith("/ohb_brand/icon/"))
            self.assertEqual(icon["type"], "image/png")
        self.assertEqual(OhbWebManifest()._icon_path(), "ohb_brand/static/img/mark-192.png")

    def test_webmanifest_default_name(self):
        self.company.write({"ohb_brand_name": False})
        with mocked_request(self.env):
            manifest = OhbWebManifest()._get_webmanifest()
        self.assertEqual(manifest["name"], "Oh BOSs")

    def test_icon_sizes(self):
        self.assertEqual(brand_controllers.nearest_icon_size("abc"), 192)
        self.assertEqual(brand_controllers.nearest_icon_size(None), 192)
        self.assertEqual(brand_controllers.nearest_icon_size("512"), 512)
        self.assertEqual(brand_controllers.nearest_icon_size(16), 32)
        self.assertEqual(brand_controllers.nearest_icon_size(192), 192)
        self.assertEqual(brand_controllers.nearest_icon_size(4096), 512)

    def test_icon_without_upload_is_default_mark(self):
        for size in brand_controllers.ICON_SIZES:
            with self.subTest(size=size):
                self.assertEqual(brand_controllers.brand_icon(self.env, size), default_mark(size))

    def test_icon_controller_resizes_upload(self):
        self.company.write({"ohb_brand_icon": base64.b64encode(png((600, 400)))})
        controller = brand_controllers.OhbBrand()
        endpoint = brand_controllers.OhbBrand.icon.original_endpoint
        with mocked_request(self.env):
            response = endpoint(controller, size=192)
        self.assertEqual(response["headers"]["Content-Type"], "image/png")
        image = Image.open(io.BytesIO(response["data"]))
        self.assertEqual(image.format, "PNG")
        self.assertEqual(image.size, (192, 192))

    def test_icon_controller_default(self):
        controller = brand_controllers.OhbBrand()
        endpoint = brand_controllers.OhbBrand.icon.original_endpoint
        with mocked_request(self.env):
            response = endpoint(controller, size=180)
        self.assertEqual(response["data"], default_mark(180))

    def test_icon_controller_bad_size_falls_back(self):
        controller = brand_controllers.OhbBrand()
        endpoint = brand_controllers.OhbBrand.icon.original_endpoint
        with mocked_request(self.env):
            response = endpoint(controller, size="abc")
            large = endpoint(controller, size="9999")
        self.assertEqual(response["data"], default_mark(192))
        self.assertEqual(response["headers"]["Content-Type"], "image/png")
        self.assertEqual(large["data"], default_mark(512))

    def _store_icon_bypassing_checks(self, raw):
        self.env["ir.attachment"].create(
            {
                "name": "ohb_brand_icon",
                "res_model": "res.company",
                "res_field": "ohb_brand_icon",
                "res_id": self.company.id,
                "datas": base64.b64encode(raw),
            }
        )
        self.company.invalidate_recordset(["ohb_brand_icon"])
        self.assertTrue(self.company.ohb_brand_icon)

    @mute_logger("odoo.addons.ohb_brand.controllers.main")
    def test_stored_svg_icon_serves_default_mark(self):
        self._store_icon_bypassing_checks(SVG)
        self.assertEqual(brand_controllers.brand_icon(self.env, 192), default_mark(192))

    @mute_logger("odoo.addons.ohb_brand.controllers.main")
    def test_stored_webp_icon_serves_default_mark(self):
        self._store_icon_bypassing_checks(WEBP)
        self.assertEqual(brand_controllers.brand_icon(self.env, 512), default_mark(512))

    def test_svg_icon_rejected(self):
        with self.assertRaises(ValidationError):
            self.company.write({"ohb_brand_icon": base64.b64encode(SVG)})

    def test_webp_icon_rejected(self):
        with self.assertRaises(ValidationError):
            self.company.write({"ohb_brand_icon": base64.b64encode(WEBP)})

    def test_name_is_read_from_main_company(self):
        second = self.env["res.company"].create({"name": "Second", "ohb_brand_name": "Other"})
        self.assertEqual(second.ohb_brand_name, "Other")
        current = self.env["res.company"].with_company(second).env.company
        self.assertEqual(current, second)
        self.assertEqual(current.browse()._ohb_brand_name(), "Test Shop")

    def test_session_info(self):
        with self._patched_super("session_info", {"uid": 1}):
            info = OhbIrHttp.session_info(self.env["ir.http"])
        self.assertEqual(info["uid"], 1)
        self.assertEqual(info["ohb_brand"], {"name": "Test Shop", "navbar_logo": False})
        self.company.write({"logo": base64.b64encode(png((64, 64))), "ohb_brand_navbar_logo": True})
        with self._patched_super("session_info", {}):
            info = OhbIrHttp.session_info(self.env["ir.http"])
        self.assertTrue(
            info["ohb_brand"]["navbar_logo"].startswith(
                f"/web/binary/company_logo?company={self.company.id}&unique="
            )
        )

    def test_webclient_rendering_context(self):
        with self._patched_super("webclient_rendering_context", {"color_scheme": "light"}):
            context = OhbIrHttp.webclient_rendering_context(self.env["ir.http"])
        self.assertEqual(context["color_scheme"], "light")
        self.assertEqual(
            context["ohb_brand_theme_color"], self.company._ohb_brand_tokens()["primary"]
        )

    def _apply(self, base_xmlid, xmlid):
        base = self.env.ref(base_xmlid)
        view = self.env.ref(xmlid)
        self.assertEqual(view.inherit_id, base)
        return view.apply_inheritance_specs(
            etree.fromstring(base.arch), etree.fromstring(view.arch)
        )

    def test_login_layout(self):
        arch = self._apply("web.login_layout", "ohb_brand.login_layout")
        body_class = arch.xpath("//t[@t-set='body_classname']")[0].get("t-value")
        self.assertIn("o_ohb_login", body_class)
        self.assertFalse(arch.xpath("//a[contains(@href, 'odoo.com')]"))
        self.assertTrue(arch.xpath("//div[contains(@class, 'o_ohb_login_name')]"))
        logo = arch.xpath("//img[contains(@t-attf-src, 'company_logo')]")[0]
        self.assertEqual(logo.get("t-att-alt"), "res_company.browse()._ohb_brand_name()")
        self.assertIsNone(logo.get("alt"))
        text = etree.tostring(arch, encoding="unicode")
        self.assertNotIn("odoo.com", text)

    def test_login_layout_combined(self):
        combined = etree.tostring(
            self.env.ref("web.login_layout")._get_combined_arch(), encoding="unicode"
        )
        self.assertNotIn("odoo.com", combined)
        website_login = self.env.ref("website.login_layout", raise_if_not_found=False)
        if website_login and website_login.active:
            self.assertIn("website.layout", combined)
        else:
            self.assertIn("o_ohb_login", combined)

    def test_layout_title_and_icon(self):
        arch = self._apply("web.layout", "ohb_brand.layout")
        self.assertIn(
            "res_company.browse()._ohb_brand_name()", arch.xpath("//title")[0].get("t-esc")
        )
        self.assertIn(
            "/ohb_brand/icon/32", arch.xpath("//link[@rel='shortcut icon']")[0].get("t-att-href")
        )

    def test_webclient_bootstrap(self):
        arch = self._apply("web.webclient_bootstrap", "ohb_brand.webclient_bootstrap")
        meta = arch.xpath("//meta[@name='theme-color']")[0]
        self.assertIn("ohb_brand_theme_color", meta.get("t-att-content"))
        touch_icon = arch.xpath("//link[@rel='apple-touch-icon']")[0]
        self.assertEqual(touch_icon.get("href"), "/ohb_brand/icon/180")

    def test_no_vendor_promotion(self):
        html = str(
            self.env["ir.qweb"]._render(
                "web.brand_promotion_message", {"_message": "", "_utm_medium": "portal"}
            )
        )
        self.assertNotIn("odoo.com", html)
        self.assertNotIn("Powered by", html)
