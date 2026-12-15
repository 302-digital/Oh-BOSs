from odoo.http import request

from odoo.addons.web.controllers.webmanifest import WebManifest

from .main import ICON_SIZES


class OhbWebManifest(WebManifest):
    def _get_webmanifest(self):
        manifest = super()._get_webmanifest()
        company = request.env["res.company"]._ohb_brand_main_company()
        name = company._ohb_brand_name()
        tokens = company._ohb_brand_tokens()
        unique = int(company.write_date.timestamp()) if company.write_date else 0
        manifest.update(
            name=name,
            short_name=name,
            theme_color=tokens["primary"],
            background_color=tokens["page"],
            icons=[
                {
                    "src": f"/ohb_brand/icon/{size}?unique={unique}",
                    "sizes": f"{size}x{size}",
                    "type": "image/png",
                }
                for size in ICON_SIZES
                if size >= 192
            ],
        )
        return manifest

    def _icon_path(self):
        return "ohb_brand/static/img/mark-192.png"
