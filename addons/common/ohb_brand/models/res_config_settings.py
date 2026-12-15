from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ohb_brand_name = fields.Char(related="company_id.ohb_brand_name", readonly=False)
    ohb_brand_logo = fields.Binary(related="company_id.logo", readonly=False)
    ohb_brand_icon = fields.Image(related="company_id.ohb_brand_icon", readonly=False)
    ohb_brand_navbar_logo = fields.Boolean(
        related="company_id.ohb_brand_navbar_logo", readonly=False
    )
    ohb_brand_primary = fields.Char(related="company_id.ohb_brand_primary", readonly=False)
    ohb_brand_secondary = fields.Char(related="company_id.ohb_brand_secondary", readonly=False)
    ohb_brand_background = fields.Char(
        related="company_id.ohb_brand_background", readonly=False
    )
    ohb_brand_text = fields.Char(related="company_id.ohb_brand_text", readonly=False)
    ohb_brand_palette_id = fields.Many2one("ohb.brand.palette", string="Preset")
    ohb_brand_contrast_warnings = fields.Text(
        string="Contrast warnings", compute="_compute_ohb_brand_contrast_warnings"
    )

    @api.depends(
        "ohb_brand_primary", "ohb_brand_secondary", "ohb_brand_background", "ohb_brand_text"
    )
    def _compute_ohb_brand_contrast_warnings(self):
        for settings in self:
            seeds = {
                "primary": settings.ohb_brand_primary,
                "secondary": settings.ohb_brand_secondary,
                "background": settings.ohb_brand_background,
                "text": settings.ohb_brand_text,
            }
            warnings = self.env["res.company"]._ohb_brand_contrast_warnings(seeds)
            settings.ohb_brand_contrast_warnings = "\n".join(warnings) or False

    @api.onchange("ohb_brand_palette_id")
    def _onchange_ohb_brand_palette_id(self):
        if self.ohb_brand_palette_id:
            seeds = self.ohb_brand_palette_id._ohb_seeds()
            self.ohb_brand_primary = seeds["primary"]
            self.ohb_brand_secondary = seeds["secondary"]
            self.ohb_brand_background = seeds["background"]
            self.ohb_brand_text = seeds["text"]

    def action_ohb_brand_reset(self):
        self.ensure_one()
        palette = self.env.ref("ohb_brand.palette_neutral")
        self.company_id.ohb_brand_apply_palette(palette)
        return {"type": "ir.actions.client", "tag": "reload"}
