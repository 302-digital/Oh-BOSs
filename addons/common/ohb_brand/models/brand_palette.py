from odoo import api, fields, models
from odoo.exceptions import ValidationError

from . import brand_tokens

SEED_FIELDS = {
    "primary": "primary_color",
    "secondary": "secondary_color",
    "background": "background_color",
    "text": "text_color",
}


def check_hex(env, value):
    if not brand_tokens.is_hex(value):
        raise ValidationError(
            env._("A colour must be written as #rrggbb, got %(value)s.", value=value or "")
        )


class OhbBrandPalette(models.Model):
    _name = "ohb.brand.palette"
    _description = "Brand palette"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    primary_color = fields.Char(
        string="Primary colour", required=True, default=brand_tokens.DEFAULT_SEEDS["primary"]
    )
    secondary_color = fields.Char(
        string="Secondary colour", required=True, default=brand_tokens.DEFAULT_SEEDS["secondary"]
    )
    background_color = fields.Char(
        string="Background colour",
        required=True,
        default=brand_tokens.DEFAULT_SEEDS["background"],
    )
    text_color = fields.Char(
        string="Text colour", required=True, default=brand_tokens.DEFAULT_SEEDS["text"]
    )

    @api.constrains(*SEED_FIELDS.values())
    def _check_colors(self):
        for palette in self:
            for field_name in SEED_FIELDS.values():
                check_hex(self.env, palette[field_name])

    def _ohb_seeds(self):
        self.ensure_one()
        return {seed: self[field_name].lower() for seed, field_name in SEED_FIELDS.items()}
