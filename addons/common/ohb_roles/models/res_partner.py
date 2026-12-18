from odoo import api, models
from odoo.exceptions import AccessError

IMAGE_FIELDS = ("image_1920", "image_1024", "image_512", "image_256", "image_128")
STRUCTURAL_FIELDS = ("active", "parent_id", "is_company", "company_id")


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.model
    def _ohb_company_identity_fields(self):
        company = self.env["res.company"]
        fields_set = set(IMAGE_FIELDS) | set(STRUCTURAL_FIELDS)
        fields_set.update(company._get_company_address_field_names())
        for field in company._fields.values():
            if field.related and field.related.startswith("partner_id."):
                path = field.related.split(".")
                if len(path) == 2:
                    fields_set.add(path[1])
        return fields_set

    def write(self, vals):
        if not self.env.su and self and not self.env.user.has_group("base.group_erp_manager"):
            if self._ohb_company_identity_fields().intersection(vals):
                is_company_partner = (
                    self.env["res.company"]
                    .sudo()
                    .with_context(active_test=False)
                    .search_count([("partner_id", "in", self.ids)])
                )
                if is_company_partner:
                    raise AccessError(
                        self.env._(
                            "Only an administrator can change the shop's own contact details."
                        )
                    )
        return super().write(vals)
