from unittest.mock import patch

from odoo.tests import new_test_user, tagged
from odoo.tools import html2plaintext

from .common import OhbBotCase, make_update


@tagged("post_install", "-at_install")
class TestOperator(OhbBotCase):
    def _operator(self, chat):
        operator = new_test_user(
            self.env,
            login=f"ohb_test_operator_{chat.id}",
            groups="base.group_user,ohb_bot.group_operator",
        )
        chat.add_members(partner_ids=operator.partner_id.ids)
        return operator

    def _operator_post(self, chat, operator, body, attachments=None):
        with patch.object(self.Service, "_send") as send, self.capture_webhooks() as queued:
            message = chat.with_user(operator).message_post(
                body=body,
                message_type="comment",
                subtype_xmlid="mail.mt_comment",
                attachments=attachments or [],
            )
        return message, queued, [c.args[1] for c in send.call_args_list]

    def _copies(self, lead, operator):
        return lead.message_ids.filtered(
            lambda m: m.message_type == "comment" and m.author_id == operator.partner_id
        )

    def test_reply_refused_in_operator_mode(self):
        self.receive(make_update(1, "Hello"))
        lead = self.leads()
        lead.ohb_bot_dialog_mode = "operator"
        message_id, send = self.bot_reply(lead, "Hello")
        self.assertFalse(message_id)
        send.assert_not_called()

    def test_operator_mode_mirrors_without_webhook(self):
        self.receive(make_update(1, "Hello"))
        lead = self.leads()
        lead.ohb_bot_dialog_mode = "operator"
        hooks = self.receive(make_update(2, "A person, please"))
        self.assertEqual(len(self.customer_messages(lead)), 2)
        self.assertEqual(hooks, [])

    def test_operator_chat_reply_is_copied_into_the_lead(self):
        self.receive(make_update(1, "Do you have this in blue?"))
        lead = self.leads()
        chat = lead.ohb_bot_channel_id
        operator = self._operator(chat)
        message, hooks, sent = self._operator_post(chat, operator, "Yes, in blue for 28")
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].mail_message_id, message)
        copies = self._copies(lead, operator)
        self.assertEqual(len(copies), 1)
        self.assertEqual(html2plaintext(copies.body).strip(), "Yes, in blue for 28")
        self.assertEqual(copies.subtype_id, self.env.ref("mail.mt_comment"))
        self.assertFalse(
            copies.notification_ids.filtered(lambda n: n.notification_type == "gateway")
        )
        self.assertEqual(message.gateway_message_id, copies)
        self.assertEqual(hooks, [])
        hooks = self.receive(make_update(2, "Thank you"))
        self.assertEqual(len(self.customer_messages(lead)), 2)
        self.assertEqual(len(hooks), 1)
        self.assertEqual(len(self._copies(lead, operator)), 1)

    def test_operator_attachment_note(self):
        self.receive(make_update(1, "Hello"))
        lead = self.leads()
        chat = lead.ohb_bot_channel_id
        operator = self._operator(chat)
        self._operator_post(chat, operator, "Photo", attachments=[("photo.txt", b"data")])
        copies = self._copies(lead, operator)
        self.assertEqual(len(copies), 1)
        self.assertIn("Attachments in the chat: 1", copies.body)
        self.assertFalse(copies.attachment_ids)

    def test_bot_answers_are_not_copied_back(self):
        self.receive(make_update(1, "Hello"))
        lead = self.leads()
        reply_id, _send = self.bot_reply(lead, "Hello! How can I help?")
        bot_messages = lead.message_ids.filtered(lambda m: m.author_id == self.bot_user.partner_id)
        self.assertEqual(bot_messages.ids, [reply_id])
        self.assertEqual(len(self.customer_messages(lead)), 1)

    def test_operator_reply_without_lead_is_not_copied(self):
        self.receive(make_update(1, "Hello", user_id=777), gateway=self.plain_gateway)
        chat = self.env["discuss.channel"].search([("gateway_id", "=", self.plain_gateway.id)])
        operator = self._operator(chat)
        message, hooks, sent = self._operator_post(chat, operator, "Hi")
        self.assertEqual(len(sent), 1)
        self.assertFalse(message.gateway_message_id)
        self.assertFalse(
            self.env["mail.message"].search(
                [("model", "=", "crm.lead"), ("author_id", "=", operator.partner_id.id)]
            )
        )
        self.assertEqual(hooks, [])
