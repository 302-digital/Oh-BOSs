from odoo import fields, models


class MailGateway(models.Model):
    _inherit = "mail.gateway"

    ohb_bot_enabled = fields.Boolean(
        string="Customer bot: create leads",
        help="A new chat creates a contact and a CRM lead, every message of the chat is copied "
        "into the lead and the customer bot service is called.",
    )

    def _ohb_bot_company(self):
        self.ensure_one()
        return self.company_id or self.env.company
