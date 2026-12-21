from odoo import api, models
from odoo.exceptions import AccessError


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    def _ohb_check_company_identity(self, targets):
        partner = self.env["res.partner"]
        if not partner._ohb_guard_active():
            return
        protected = partner._ohb_company_identity_fields()
        ids = {
            res_id
            for res_model, res_id, res_field in targets
            if res_model == "res.partner" and res_id and res_field in protected
        }
        if ids and partner.browse(ids)._ohb_is_company_partner():
            raise AccessError(
                self.env._("Only an administrator can change the shop's own contact details.")
            )

    def _ohb_current_targets(self):
        return [(a.res_model, a.res_id, a.res_field) for a in self.sudo()]

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if records and self.env["res.partner"]._ohb_guard_active():
            self._ohb_check_company_identity(records._ohb_current_targets())
        return records

    def write(self, vals):
        if self and self.env["res.partner"]._ohb_guard_active():
            targets = self._ohb_current_targets()
            if {"res_model", "res_id", "res_field"} & set(vals):
                targets += [
                    (
                        vals.get("res_model", model),
                        vals.get("res_id", res_id),
                        vals.get("res_field", field),
                    )
                    for model, res_id, field in targets
                ]
            self._ohb_check_company_identity(targets)
        return super().write(vals)

    def unlink(self):
        if self and self.env["res.partner"]._ohb_guard_active():
            self._ohb_check_company_identity(self._ohb_current_targets())
        return super().unlink()
