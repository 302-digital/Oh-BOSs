from odoo import api, models, tools
from odoo.exceptions import AccessError

IMAGE_FIELDS = ("image_1920", "image_1024", "image_512", "image_256", "image_128")
STRUCTURAL_FIELDS = ("active", "parent_id", "is_company", "company_id")


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.model
    @tools.ormcache()
    def _ohb_company_identity_fields(self):
        company = self.env["res.company"]
        fields_set = set(IMAGE_FIELDS) | set(STRUCTURAL_FIELDS)
        fields_set.update(company._get_company_address_field_names())
        for field in company._fields.values():
            if field.related and field.related.startswith("partner_id."):
                path = field.related.split(".")
                if len(path) == 2:
                    fields_set.add(path[1])
        return frozenset(fields_set)

    @api.model
    def _ohb_guard_active(self):
        return not self.env.su and not self.env.user.has_group("base.group_erp_manager")

    def _ohb_is_company_partner(self):
        if not self.ids:
            return False
        return bool(
            self.env["res.company"]
            .sudo()
            .with_context(active_test=False)
            .search_count([("partner_id", "in", self.ids)])
        )

    def write(self, vals):
        if self and self._ohb_guard_active():
            if self._ohb_company_identity_fields().intersection(vals):
                if self._ohb_is_company_partner():
                    raise AccessError(
                        self.env._(
                            "Only an administrator can change the shop's own contact details."
                        )
                    )
        return super().write(vals)

    def _handle_first_contact_creation(self):
        if self._ohb_guard_active() and self.parent_id._ohb_is_company_partner():
            return None
        return super()._handle_first_contact_creation()
