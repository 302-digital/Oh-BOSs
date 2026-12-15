import logging
from functools import partial

import requests
from markupsafe import Markup

from odoo import api, fields, models
from odoo.tools import html2plaintext

from .links import parse_hosts, text_to_html, url_host

_logger = logging.getLogger(__name__)

PARAM_URL = "ohb_bot.webhook_url"
PARAM_TOKEN = "ohb_bot.webhook_token"
PARAM_PUBLIC_URL = "ohb_bot.public_url"
PARAM_LINK_HOSTS = "ohb_bot.link_hosts"
TOKEN_HEADER = "X-OHB-Bot-Token"
TIMEOUT = (2, 3)
CONTEXT_VERSION = 1
DRY_RUN_NOTE = "ohb_bot dry run: the answer was not sent to the customer."


def _post_webhook(url, token, payload):
    try:
        response = requests.post(url, json=payload, headers={TOKEN_HEADER: token}, timeout=TIMEOUT)
        if response.status_code >= 300:
            _logger.warning(
                "ohb_bot webhook: HTTP %s for lead %s message %s",
                response.status_code,
                payload["lead_id"],
                payload["message_id"],
            )
    except Exception as exc:
        _logger.warning(
            "ohb_bot webhook failed for lead %s message %s: %s",
            payload["lead_id"],
            payload["message_id"],
            exc.__class__.__name__,
        )


def bot_partners(env):
    group = env.ref("ohb_bot.group_bot", raise_if_not_found=False)
    return group.sudo().all_user_ids.partner_id if group else env["res.partner"]


class CrmLead(models.Model):
    _inherit = "crm.lead"

    ohb_bot_dialog_mode = fields.Selection(
        [("bot", "Bot"), ("operator", "Operator")],
        string="Dialog mode",
        default="bot",
        required=True,
        tracking=True,
        help="Bot: the AI consultant answers the customer. Operator: a person answers and the "
        "bot stays silent.",
    )
    ohb_bot_channel_id = fields.Many2one(
        "discuss.channel",
        string="Chat",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        help="Telegram chat this lead was created from.",
    )

    @api.model
    def _ohb_bot_public_url(self):
        params = self.env["ir.config_parameter"].sudo()
        url = params.get_param(PARAM_PUBLIC_URL) or params.get_param("web.base.url") or ""
        return url.rstrip("/")

    @api.model
    def _ohb_bot_link_hosts(self):
        hosts = parse_hosts(self.env["ir.config_parameter"].sudo().get_param(PARAM_LINK_HOSTS))
        host = url_host(self._ohb_bot_public_url())
        if host:
            hosts.add(host)
        return hosts

    def _ohb_bot_notify(self, message):
        self.ensure_one()
        if self.ohb_bot_dialog_mode != "bot" or not self.active or self.won_status == "won":
            return False
        params = self.env["ir.config_parameter"].sudo()
        url, token = params.get_param(PARAM_URL), params.get_param(PARAM_TOKEN)
        if not url or not token:
            _logger.info("ohb_bot: webhook not configured, lead %s not sent to the bot", self.id)
            return False
        payload = {"lead_id": self.id, "message_id": message.id}
        self.env.cr.postcommit.add(partial(_post_webhook, url, token, payload))
        return True

    def _ohb_bot_gateway_link(self):
        self.ensure_one()
        chat = self.sudo().ohb_bot_channel_id
        if not chat or not self.partner_id:
            return self.env["res.partner.gateway.channel"]
        return (
            self.env["res.partner.gateway.channel"]
            .sudo()
            .search(
                [
                    ("partner_id", "=", self.partner_id.id),
                    ("gateway_id", "=", chat.gateway_id.id),
                    ("gateway_token", "=", chat.gateway_channel_token),
                ],
                limit=1,
            )
        )

    def ohb_bot_reply(self, body):
        self.ensure_one()
        body = (body or "").strip()
        if not body or self.ohb_bot_dialog_mode != "bot" or not self.ohb_bot_channel_id:
            return False
        link = self._ohb_bot_gateway_link()
        if not link:
            return False
        message = self.message_post(
            body=text_to_html(body, self._ohb_bot_link_hosts()),
            message_type="comment",
            subtype_xmlid="mail.mt_comment",
            gateway_notifications=[
                {
                    "partner_id": self.partner_id.id,
                    "channel_type": "gateway",
                    "gateway_channel_id": link.id,
                }
            ],
        )
        return message.id

    def _ohb_bot_operators(self):
        self.ensure_one()
        bots = bot_partners(self.env)

        def usable(users):
            return users.filtered(
                lambda u: u.active and not u.share and u.partner_id not in bots
            ).sorted("id")

        group = self.env.ref("ohb_bot.group_operator", raise_if_not_found=False)
        operators = usable(group.sudo().all_user_ids) if group else self.env["res.users"]
        return operators or usable(self.sudo().team_id.member_ids)

    def _ohb_bot_last_customer_text(self):
        self.ensure_one()
        messages = self.sudo().message_ids.filtered(
            lambda m: m.message_type == "comment" and m.author_id == self.partner_id
        )
        return html2plaintext(messages[:1].body or "").strip() if messages else ""

    def ohb_bot_handover(self, reason=None):
        self.ensure_one()
        if not self.ohb_bot_channel_id:
            return False
        if self.ohb_bot_dialog_mode == "operator":
            return True
        self.write({"ohb_bot_dialog_mode": "operator"})
        operators = self._ohb_bot_operators()
        if not operators:
            _logger.warning("ohb_bot: no operator for the hand-over of lead %s", self.id)
            return True
        lead = self.sudo()
        if not lead.user_id:
            lead.user_id = operators[0]
        lead.message_subscribe(partner_ids=operators.partner_id.ids)
        text = self._ohb_bot_last_customer_text()
        for operator in operators:
            localized = lead.with_context(lang=operator.lang or self.env.lang)
            note = Markup("<p>%s</p>") % text if text else Markup()
            if reason:
                note += Markup("<p>%s</p>") % localized.env._("Reason: %s", reason)
            localized.activity_schedule(
                "mail.mail_activity_data_todo",
                date_deadline=fields.Date.context_today(self),
                summary=localized.env._("Customer is waiting for an answer"),
                note=note,
                user_id=operator.id,
            )
        return True

    def _ohb_bot_cart_enabled(self):
        return False

    def ohb_bot_make_cart(self, lines):
        self.ensure_one()
        return False

    def ohb_bot_dry_run_note(self):
        self.ensure_one()
        message = self.message_post(
            body=Markup("<p>%s</p>") % DRY_RUN_NOTE,
            message_type="comment",
            subtype_xmlid="mail.mt_note",
        )
        return message.id

    def _ohb_bot_strings(self, lang):
        env = self.with_context(lang=lang).env
        return {
            "cart_open": env._("Open cart"),
            "cart_total": env._("total"),
            "wiki_placeholder": env._("TO BE FILLED"),
        }

    def _ohb_bot_wiki_readable(self):
        return "document.page" in self.env and self.env["document.page"].has_access("read")

    def ohb_bot_context(self):
        self.ensure_one()
        company = self.company_id or self.env.company
        langs = self.env["res.lang"].search([("active", "=", True)], order="id")
        codes = langs.mapped("code")
        default_lang = company.partner_id.lang if company.partner_id.lang in codes else None
        default_lang = default_lang or (codes[0] if codes else None)
        currency = company.currency_id
        customer_lang = self.partner_id.lang if self.partner_id.lang in codes else None
        profile = self.env["ohb.bot.profile"]._ohb_bot_active()
        return {
            "version": CONTEXT_VERSION,
            "shop": {
                "name": company.name,
                "currency": {
                    "code": currency.name,
                    "symbol": currency.symbol,
                    "position": currency.position,
                    "decimals": currency.decimal_places,
                },
                "languages": [
                    {"code": lang.code, "iso": lang.iso_code, "name": lang.name} for lang in langs
                ],
                "default_lang": default_lang,
                "public_url": self._ohb_bot_public_url(),
                "link_hosts": sorted(self._ohb_bot_link_hosts()),
            },
            "customer": {"lang": customer_lang},
            "capabilities": {
                "cart": bool(self._ohb_bot_cart_enabled()),
                "wiki": bool(self._ohb_bot_wiki_readable()),
            },
            "profile": profile._ohb_bot_payload() if profile else None,
            "strings": {code: self._ohb_bot_strings(code) for code in codes},
        }
