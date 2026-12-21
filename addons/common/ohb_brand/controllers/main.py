import base64
import logging

from odoo import http
from odoo.exceptions import UserError
from odoo.http import request
from odoo.tools import file_open
from odoo.tools.image import image_process
from odoo.tools.mimetypes import guess_mimetype

_logger = logging.getLogger(__name__)

ICON_SIZES = (32, 180, 192, 512)
DEFAULT_ICON_SIZE = 192
RASTER_MIMETYPES = ("image/png", "image/jpeg", "image/gif")


def nearest_icon_size(size):
    try:
        size = int(size)
    except (TypeError, ValueError):
        size = DEFAULT_ICON_SIZE
    return min(ICON_SIZES, key=lambda s: (abs(s - size), s))


def default_icon(size):
    with file_open(f"ohb_brand/static/img/mark-{size}.png", "rb") as f:
        return f.read()


def brand_icon(env, size):
    size = nearest_icon_size(size)
    company = env["res.company"]._ohb_brand_main_company()
    icon = company.with_context(bin_size=False).ohb_brand_icon
    if icon:
        try:
            raw = base64.b64decode(icon)
            if guess_mimetype(raw, "") in RASTER_MIMETYPES:
                return image_process(raw, size=(size, size), crop="center", output_format="PNG")
            _logger.warning("Brand icon is not a raster image, using the default mark")
        except (UserError, ValueError, OSError):
            _logger.warning("Brand icon could not be processed, using the default mark")
    return default_icon(size)


class OhbBrand(http.Controller):
    @http.route(
        ["/ohb_brand/icon", "/ohb_brand/icon/<int:size>"],
        type="http",
        auth="public",
        methods=["GET"],
        readonly=True,
    )
    def icon(self, size=DEFAULT_ICON_SIZE, **kwargs):
        content = brand_icon(request.env, size)
        return request.make_response(
            content,
            headers=[("Content-Type", "image/png"), ("Cache-Control", "public, max-age=3600")],
        )
