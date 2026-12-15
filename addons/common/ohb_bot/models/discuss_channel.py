import logging

from markupsafe import Markup

from odoo import api, models
from odoo.exceptions import ValidationError

from .crm_lead import bot_partners

_logger = logging.getLogger(__name__)


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    def _subscribe_users_automatically_get_members(self):
        members = super()._subscribe_users_automatically_get_members()
        bots = set(bot_partners(self.env).ids)
        if not bots:
            return members
        return {
            channel_id: [p for p in partner_ids if p not in bots]
            for channel_id, partner_ids in members.items()
        }

    def _add_members(self, *, guests=None, partners=None, users=None, **kwargs):
        bots = bot_partners(self.env)
        partners = partners or self.env["res.partner"]
        if users:
            partners |= users.partner_id
        others = self.filtered(lambda c: c.channel_type != "gateway")
        if not others or not (partners & bots):
            return super()._add_members(guests=guests, partners=partners, **kwargs)
        new_members = self.env["discuss.channel.member"]
        gateway_chats = self - others
        if gateway_chats:
            new_members |= super(DiscussChannel, gateway_chats)._add_members(
                guests=guests, partners=partners, **kwargs
            )
        return new_members | super(DiscussChannel, others)._add_members(
            guests=guests, partners=partners - bots, **kwargs
        )

    def message_post(self, **kwargs):
        message = super().message_post(**kwargs)
        if message and len(self) == 1 and self.channel_type == "gateway":
            try:
                with self.env.cr.savepoint():
                    self._ohb_bot_copy_operator_message(message)
            except Exception:
                _logger.exception("ohb_bot: copy of operator message %s failed", message.id)
        return message

    def _ohb_bot_copy_operator_message(self, message):
        self.ensure_one()
        if self.env.context.get("no_gateway_notification"):
            return False
        channel, message = self.sudo(), message.sudo()
        gateway = channel.gateway_id
        if (
            not gateway.ohb_bot_enabled
            or message.message_type != "comment"
            or message.gateway_message_id
            or message.model != "discuss.channel"
            or message.res_id != channel.id
        ):
            return False
        author = message.author_id
        excluded = (
            bot_partners(self.env)
            | self.env.ref("base.partner_root")
            | gateway.webhook_user_id.partner_id
        )
        if not author or author in excluded or not author.user_ids.filtered(lambda u: not u.share):
            return False
        lead = (
            self.env["crm.lead"]
            .sudo()
            .search(
                [("ohb_bot_channel_id", "=", channel.id), ("won_status", "=", "pending")],
                order="id desc",
                limit=1,
            )
        )
        if not lead:
            return False
        body = message.body or Markup()
        if message.attachment_ids:
            note = lead.with_context(lang=author.lang or self.env.lang).env._(
                "Attachments in the chat: %s", len(message.attachment_ids)
            )
            body = Markup("%s<p><i>%s</i></p>") % (body, note)
        copy = lead.with_context(
            mail_create_nosubscribe=True, mail_post_autofollow=False
        ).message_post(
            body=body,
            author_id=author.id,
            message_type="comment",
            subtype_xmlid="mail.mt_comment",
        )
        message.gateway_message_id = copy
        return copy


class DiscussChannelMember(models.Model):
    _inherit = "discuss.channel.member"

    @api.constrains("partner_id", "channel_id")
    def _check_ohb_bot_member(self):
        bots = bot_partners(self.env)
        if bots and any(
            m.partner_id in bots and m.channel_id.channel_type != "gateway" for m in self
        ):
            raise ValidationError(
                self.env._("The customer bot cannot be a member of Discuss channels or chats.")
            )
