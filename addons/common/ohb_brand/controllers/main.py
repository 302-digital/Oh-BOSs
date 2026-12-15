import base64
import logging

from odoo import http
from odoo.http import request
from odoo.tools import file_open
from odoo.tools.image import image_process

_logger = logging.getLogger(__name__)

ICON_SIZES = (32, 180, 192, 512)


def nearest_icon_size(size):
    return min(ICON_SIZES, key=lambda s: (abs(s - size), s))


def default_icon(size):
    with file_open(f"ohb_brand/static/img/mark-{size}.png", "rb") as f:
        return f.read()


def brand_icon(env, size):
    size = nearest_icon_size(size)
    try:
        company = env["res.company"]._ohb_brand_main_company()
        if company.ohb_brand_icon:
            raw = base64.b64decode(company.ohb_brand_icon)
            return image_process(raw, size=(size, size), crop="center", output_format="PNG")
    except Exception:
        _logger.warning("Brand icon could not be processed, using the default mark", exc_info=True)
    return default_icon(size)


class OhbBrand(http.Controller):
    @http.route(
        ["/ohb_brand/icon", "/ohb_brand/icon/<int:size>"],
        type="http",
        auth="public",
        methods=["GET"],
        readonly=True,
    )
    def icon(self, size=192, **kwargs):
        content = brand_icon(request.env, size)
        return request.make_response(
            content,
            headers=[("Content-Type", "image/png"), ("Cache-Control", "public, max-age=3600")],
        )
