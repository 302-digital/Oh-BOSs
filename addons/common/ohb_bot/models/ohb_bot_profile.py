import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

TEXT_FIELDS = (
    "persona",
    "selection_questions",
    "recommendation_rules",
    "prohibited",
    "handover_rules",
    "extra_rules",
)


class OhbBotProfile(models.Model):
    _name = "ohb.bot.profile"
    _description = "Customer bot profile"
    _order = "sequence, id"

    code = fields.Char(required=True, copy=False)
    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    persona = fields.Text(help="Who the consultant is and the tone of the dialog.")
    selection_questions = fields.Text(help="What to ask before recommending, in which order.")
    recommendation_rules = fields.Text(help="How to present products and what to warn about.")
    prohibited = fields.Text(help="What never to advise or discuss.")
    handover_rules = fields.Text(help="When to hand the dialog over to a person.")
    extra_rules = fields.Text(help="Any other instruction for the model.")
    catalog_all_attributes = fields.Boolean(
        string="All catalog attributes",
        help="Read every niche attribute the catalog returns.",
    )
    field_ids = fields.One2many(
        "ohb.bot.profile.field", "profile_id", string="Catalog fields", copy=True
    )

    _code_unique = models.Constraint("unique(code)", "The profile code must be unique.")

    def _ohb_bot_copy_code(self):
        self.ensure_one()
        base = f"{self.code}_copy"
        code, number = base, 1
        while self.with_context(active_test=False).search_count([("code", "=", code)]):
            number += 1
            code = f"{base}_{number}"
        return code

    def copy_data(self, default=None):
        default = dict(default or {})
        vals_list = super().copy_data(default=default)
        for profile, vals in zip(self, vals_list, strict=True):
            if "sequence" not in default:
                vals["sequence"] = profile.sequence - 1
            if "code" not in default:
                vals["code"] = profile._ohb_bot_copy_code()
        return vals_list

    @api.model
    def _ohb_bot_active(self):
        profiles = self.search([], order="sequence, id", limit=2)
        if len(profiles) == 2 and profiles[0].sequence == profiles[1].sequence:
            _logger.warning(
                "ohb_bot: profiles %s and %s share sequence %s, using %s",
                profiles[0].code,
                profiles[1].code,
                profiles[0].sequence,
                profiles[0].code,
            )
        return profiles[:1]

    def _ohb_bot_payload(self):
        self.ensure_one()
        payload = {"code": self.code, "name": self.name}
        payload.update({name: self[name] or "" for name in TEXT_FIELDS})
        payload["catalog"] = {
            "all_attributes": self.catalog_all_attributes,
            "fields": [
                {"key": line.key, "label": line.label or line.key, "in_header": line.in_header}
                for line in self.field_ids
            ],
        }
        return payload


class OhbBotProfileField(models.Model):
    _name = "ohb.bot.profile.field"
    _description = "Customer bot profile catalog field"
    _order = "sequence, id"

    profile_id = fields.Many2one(
        "ohb.bot.profile", required=True, ondelete="cascade", index=True
    )
    key = fields.Char(required=True, help="Catalog attribute code.")
    label = fields.Char(help="Word used for the attribute in the prompt.")
    sequence = fields.Integer(default=10)
    in_header = fields.Boolean(help="Put the value on the first line of the product.")
