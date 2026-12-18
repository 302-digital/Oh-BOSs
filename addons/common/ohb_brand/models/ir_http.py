from odoo import models


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    def session_info(self):
        info = super().session_info()
        company = self.env["res.company"]._ohb_brand_main_company()
        info["ohb_brand"] = {
            "name": company._ohb_brand_name(),
            "navbar_logo": company._ohb_brand_navbar_logo_url(),
        }
        return info

    def webclient_rendering_context(self):
        context = super().webclient_rendering_context()
        company = self.env["res.company"]._ohb_brand_main_company()
        context["ohb_brand_theme_color"] = company._ohb_brand_tokens()["primary"]
        return context
