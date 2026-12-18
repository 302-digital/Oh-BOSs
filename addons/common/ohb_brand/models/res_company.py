import base64
import binascii
import hashlib

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.mimetypes import guess_mimetype

from . import brand_tokens
from .brand_palette import check_hex

DEFAULT_BRAND_NAME = "Oh BOSs"

COMPANY_SEED_FIELDS = {
    "primary": "ohb_brand_primary",
    "secondary": "ohb_brand_secondary",
    "background": "ohb_brand_background",
    "text": "ohb_brand_text",
}

SCSS_URL = "/_custom/ohb_brand/brand-{digest}.scss"

ICON_MIMETYPES = ("image/png", "image/jpeg", "image/gif")


def normalize_seed_values(vals):
    vals = dict(vals)
    for field_name in COMPANY_SEED_FIELDS.values():
        if isinstance(vals.get(field_name), str):
            vals[field_name] = vals[field_name].strip().lower()
    return vals


class ResCompany(models.Model):
    _inherit = "res.company"

    ohb_brand_name = fields.Char(
        string="Shop name",
        help="Shown in the browser tab, dialogs, the login page and the installed app. "
        "Empty: Oh BOSs.",
    )
    ohb_brand_primary = fields.Char(
        string="Primary colour", default=brand_tokens.DEFAULT_SEEDS["primary"]
    )
    ohb_brand_secondary = fields.Char(
        string="Secondary colour", default=brand_tokens.DEFAULT_SEEDS["secondary"]
    )
    ohb_brand_background = fields.Char(
        string="Background colour", default=brand_tokens.DEFAULT_SEEDS["background"]
    )
    ohb_brand_text = fields.Char(string="Text colour", default=brand_tokens.DEFAULT_SEEDS["text"])
    ohb_brand_icon = fields.Image(
        string="App icon",
        max_width=1024,
        max_height=1024,
        help="Square image used as the browser tab icon and the installed app icon.",
    )
    ohb_brand_navbar_logo = fields.Boolean(string="Show logo in the top bar")
    ohb_brand_customized = fields.Boolean(
        string="Brand customised",
        help="Set when the owner changes the colours; a niche starting palette then no "
        "longer applies.",
    )
    ohb_brand_starting_palette_id = fields.Many2one(
        "ohb.brand.palette",
        string="Starting palette",
        readonly=True,
        ondelete="set null",
        help="The palette a niche pack applied before the owner changed the colours.",
    )

    @api.constrains(*COMPANY_SEED_FIELDS.values())
    def _check_ohb_brand_colors(self):
        for company in self:
            for field_name in COMPANY_SEED_FIELDS.values():
                if company[field_name]:
                    check_hex(self.env, company[field_name])

    @api.constrains("ohb_brand_icon")
    def _check_ohb_brand_icon(self):
        for company in self.with_context(bin_size=False):
            if not company.ohb_brand_icon:
                continue
            try:
                raw = base64.b64decode(company.ohb_brand_icon)
            except (binascii.Error, ValueError):
                raw = b""
            if guess_mimetype(raw, "") not in ICON_MIMETYPES:
                raise ValidationError(
                    self.env._("The app icon must be a PNG, JPEG or GIF image, not SVG or WebP.")
                )

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([normalize_seed_values(vals) for vals in vals_list])

    @api.model
    def _ohb_brand_main_company(self):
        company = self.env.ref("base.main_company", raise_if_not_found=False)
        return (company or self.sudo().search([], order="id", limit=1)).sudo()

    def _ohb_brand_name(self):
        company = self[:1] or self._ohb_brand_main_company()
        return company.sudo().ohb_brand_name or DEFAULT_BRAND_NAME

    def _ohb_brand_seeds(self):
        company = (self[:1] or self._ohb_brand_main_company()).sudo()
        return {
            seed: (company[field_name] or brand_tokens.DEFAULT_SEEDS[seed]).lower()
            for seed, field_name in COMPANY_SEED_FIELDS.items()
            if brand_tokens.is_hex(company[field_name] or brand_tokens.DEFAULT_SEEDS[seed])
        }

    def _ohb_brand_tokens(self):
        return brand_tokens.derive(self._ohb_brand_seeds())

    def _ohb_brand_navbar_logo_url(self):
        company = (self[:1] or self._ohb_brand_main_company()).sudo()
        if not company.ohb_brand_navbar_logo:
            return False
        if not company.with_context(bin_size=True).logo_web:
            return False
        unique = int(company.write_date.timestamp()) if company.write_date else 0
        return f"/web/binary/company_logo?company={company.id}&unique={unique}"

    @api.model
    def _ohb_brand_contrast_warnings(self, seeds):
        messages = {
            "text": self.env._(
                "The text colour has only %(ratio)s:1 contrast with the background, so text "
                "uses %(value)s instead."
            ),
            "primary": self.env._(
                "The primary colour has only %(ratio)s:1 contrast with cards, so links and "
                "text in the primary colour use %(value)s instead."
            ),
            "secondary": self.env._(
                "The secondary colour has only %(ratio)s:1 contrast with the text, so "
                "secondary surfaces use %(value)s instead."
            ),
        }
        clean = {k: v for k, v in (seeds or {}).items() if brand_tokens.is_hex(v)}
        return [
            messages[item["seed"]] % {"ratio": item["ratio"], "value": item["value"]}
            for item in brand_tokens.adjustments(clean)
        ]

    def _ohb_brand_palette_values(self, palette):
        if isinstance(palette, int):
            palette = self.env["ohb.brand.palette"].browse(palette)
        palette.ensure_one()
        return {
            COMPANY_SEED_FIELDS[seed]: value for seed, value in palette.sudo()._ohb_seeds().items()
        }

    @api.model
    def ohb_brand_preview(self, seeds):
        clean = {
            seed: value.strip().lower()
            for seed, value in (seeds or {}).items()
            if seed in brand_tokens.SEEDS
            and isinstance(value, str)
            and brand_tokens.is_hex(value.strip())
        }
        tokens = brand_tokens.derive(clean)
        return {
            "tokens": tokens,
            "css": brand_tokens.css_variables(tokens),
            "warnings": self._ohb_brand_contrast_warnings(clean),
        }

    @api.model
    def _ohb_brand_apply_starting_palette(self, palette):
        companies = self.sudo().search([("ohb_brand_customized", "=", False)])
        if companies:
            values = companies._ohb_brand_palette_values(palette)
            values["ohb_brand_starting_palette_id"] = (
                palette if isinstance(palette, int) else palette.id
            )
            companies.with_context(ohb_brand_starting=True).write(values)
        return True

    def ohb_brand_apply_palette(self, palette):
        values = self._ohb_brand_palette_values(palette)
        values["ohb_brand_customized"] = True
        self.write(values)
        return True

    def _ohb_brand_reset_palette(self):
        self.ensure_one()
        return self.env.ref("ohb_brand.palette_neutral")

    def ohb_brand_reset(self):
        for company in self:
            company.ohb_brand_apply_palette(company._ohb_brand_reset_palette())
        return True

    def write(self, vals):
        vals = normalize_seed_values(vals)
        seed_fields = set(COMPANY_SEED_FIELDS.values()) & set(vals)
        changed = self.browse()
        if seed_fields:
            changed = self.filtered(
                lambda c: any((c[f] or "") != (vals[f] or "") for f in seed_fields)
            )
        result = super().write(vals)
        if changed:
            if (
                not self.env.context.get("ohb_brand_starting")
                and "ohb_brand_customized" not in vals
            ):
                super(ResCompany, changed).write({"ohb_brand_customized": True})
            self._ohb_brand_refresh_assets()
        return result

    @api.model
    def _ohb_brand_scss(self):
        tokens = self._ohb_brand_main_company()._ohb_brand_tokens()
        return brand_tokens.scss_variables(tokens)

    @api.model
    def _ohb_brand_refresh_assets(self):
        attachment = self.env.ref("ohb_brand.brand_scss_attachment", raise_if_not_found=False)
        asset = self.env.ref("ohb_brand.brand_scss_asset", raise_if_not_found=False)
        if not (attachment and asset):
            return False
        content = self._ohb_brand_scss()
        digest = hashlib.sha256(content.encode()).hexdigest()[:16]
        url = SCSS_URL.format(digest=digest)
        attachment = attachment.sudo()
        if attachment.url != url or attachment.raw != content.encode():
            attachment.write({"raw": content.encode(), "mimetype": "text/scss", "url": url})
        asset = asset.sudo().with_context(no_cow=True)
        if asset.path != url:
            asset.write({"path": url})
        self.env.registry.clear_cache("assets")
        return True
