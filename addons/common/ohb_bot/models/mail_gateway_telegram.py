import logging
from io import BytesIO

from markupsafe import Markup
from telegram.error import BadRequest

from odoo import Command, models
from odoo.service.model import PG_CONCURRENCY_EXCEPTIONS_TO_RETRY
from odoo.tools import html2plaintext

from .crm_lead import bot_partners
from .links import html_to_telegram, tg_escape

_logger = logging.getLogger(__name__)


class MailGatewayTelegramService(models.AbstractModel):
    _inherit = "mail.gateway.telegram"

    def _ohb_bot_lock(self, gateway, token):
        self.env.cr.execute(
            "SELECT pg_advisory_xact_lock(%s, hashtext(%s))", [gateway.id, str(token)]
        )

    def _get_channel(self, gateway, token, update, force_create=False):
        if gateway.sudo().ohb_bot_enabled:
            self._ohb_bot_lock(gateway, token)
        return super()._get_channel(gateway, token, update, force_create=force_create)

    def _ohb_bot_partner_lang(self, language_code):
        code = (language_code or "").replace("-", "_").lower()
        if not code:
            return False
        langs = self.env["res.lang"].sudo().search([("active", "=", True)], order="id")
        primary = code.split("_")[0]
        for matches in (
            lambda lang: (lang.iso_code or "").lower() == code,
            lambda lang: (lang.iso_code or "").lower() == primary,
            lambda lang: lang.code.lower().split("_")[0] == primary,
        ):
            found = langs.filtered(matches)
            if found:
                return found[0].code
        return False

    def _get_author(self, gateway, update):
        message = getattr(update, "message", None)
        from_user = message and message.from_user
        if not from_user or not gateway.sudo().ohb_bot_enabled:
            return super()._get_author(gateway, update)
        token = str(from_user.id)
        self._ohb_bot_lock(gateway, token)
        link = (
            self.env["res.partner.gateway.channel"]
            .sudo()
            .search([("gateway_id", "=", gateway.id), ("gateway_token", "=", token)], limit=1)
        )
        if link:
            return link.partner_id
        name = " ".join(n for n in (from_user.first_name, from_user.last_name) if n)
        vals = {
            "name": name or (from_user.username and "@" + from_user.username) or token,
            "gateway_channel_ids": [
                Command.create({"gateway_id": gateway.id, "gateway_token": token})
            ],
        }
        lang = self._ohb_bot_partner_lang(from_user.language_code)
        if lang:
            vals["lang"] = lang
        return self.env["res.partner"].sudo().create(vals)

    def _command_start(self, gateway, update):
        chat = super()._command_start(gateway, update)
        if isinstance(chat, models.BaseModel) and chat and gateway.sudo().ohb_bot_enabled:
            self._process_update(chat, update)
        return chat

    def _process_update(self, chat, update):
        message = super()._process_update(chat, update)
        if message:
            gateway = chat.sudo().gateway_id
            if gateway.ohb_bot_enabled:
                try:
                    with self.env.cr.savepoint():
                        self._ohb_bot_receive(gateway, chat, message, update)
                except PG_CONCURRENCY_EXCEPTIONS_TO_RETRY:
                    raise
                except Exception:
                    _logger.exception(
                        "ohb_bot: lead handling failed for chat %s message %s", chat.id, message.id
                    )
        return message

    def _ohb_bot_receive(self, gateway, chat, message, update=None):
        self._ohb_bot_lock(gateway, chat.gateway_channel_token)
        company = gateway._ohb_bot_company()
        Lead = self.env["crm.lead"].sudo().with_company(company)
        lead = Lead.with_context(active_test=False).search(
            [("ohb_bot_channel_id", "=", chat.id)], order="id desc", limit=1
        )
        if not lead or not lead.active or lead.won_status in ("won", "lost"):
            lead = Lead.with_context(mail_create_nosubscribe=True).create(
                self._ohb_bot_lead_vals(gateway, chat, message)
            )
        mirror = message.gateway_message_id
        if not (mirror and mirror.model == "crm.lead" and mirror.res_id == lead.id):
            body = message.body
            caption = getattr(getattr(update, "message", None), "caption_html", None)
            if caption:
                body = Markup("%s<p>%s</p>") % (body or "", Markup(caption))
            mirror = lead.message_post(
                body=body,
                author_id=message.author_id.id,
                message_type="comment",
                subtype_xmlid="mail.mt_comment",
                gateway_type=message.gateway_type,
                attachments=[(a.name, a.raw) for a in message.sudo().attachment_ids],
            )
            if not message.gateway_message_id:
                message.sudo().gateway_message_id = mirror
        lead._ohb_bot_notify(mirror)
        return lead

    def _ohb_bot_lead_vals(self, gateway, chat, message):
        company = gateway._ohb_bot_company()
        partner = message.author_id
        team = (
            self.env["crm.team"]
            .sudo()
            .search(
                [("company_id", "in", [company.id, False])], order="sequence, id", limit=1
            )
        )
        use_lead = (
            self.env.ref("crm.group_use_lead")
            in self.env.ref("base.group_user").sudo().all_implied_ids
        )
        return {
            "name": f"{partner.name or chat.name} (Telegram)",
            "type": "lead" if use_lead else "opportunity",
            "partner_id": partner.id,
            "company_id": company.id,
            "team_id": team.id,
            "user_id": False,
            "source_id": self.env.ref("ohb_bot.utm_source_telegram").id,
            "ohb_bot_dialog_mode": "bot",
            "ohb_bot_channel_id": chat.id,
        }

    def _ohb_bot_telegram_text(self, gateway, record):
        if not gateway.sudo().ohb_bot_enabled:
            return None
        message = record.mail_message_id.sudo()
        source = message if message.model == "crm.lead" else message.gateway_message_id
        body = self._get_message_body(record)
        if source and source.model == "crm.lead":
            hosts = None
            if source.author_id and source.author_id in bot_partners(self.env):
                hosts = self.env["crm.lead"]._ohb_bot_link_hosts()
            return html_to_telegram(body, hosts)
        return tg_escape(html2plaintext(body or ""))

    async def _send_telegram(
        self, gateway, record, auto_commit=False, raise_exception=False, parse_mode=False
    ):
        text = self._ohb_bot_telegram_text(gateway, record)
        if text is None:
            return await super()._send_telegram(
                gateway,
                record,
                auto_commit=auto_commit,
                raise_exception=raise_exception,
                parse_mode=parse_mode,
            )
        bot = self._get_telegram_bot(gateway.token)
        await bot.initialize()
        chat = await bot.get_chat(record.gateway_channel_id.gateway_channel_token)
        message = False
        if text:
            try:
                message = await chat.send_message(text, parse_mode="HTML")
            except BadRequest as exc:
                _logger.warning(
                    "ohb_bot: Telegram refused the HTML of notification %s (%s), sent as plain text",
                    record.id,
                    exc,
                )
                plain = html2plaintext(self._get_message_body(record) or "")
                if plain:
                    message = await chat.send_message(plain)
        for attachment in record.mail_message_id.attachment_ids:
            if attachment.mimetype.split("/")[0] == "image":
                new_message = await chat.send_photo(BytesIO(attachment.raw))
            else:
                new_message = await chat.send_document(
                    BytesIO(attachment.raw), filename=attachment.name
                )
            if not message:
                message = new_message
        return message
