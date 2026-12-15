from unittest.mock import patch

from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import TG_USER, OhbBotCase, make_update


@tagged("post_install", "-at_install")
class TestInbound(OhbBotCase):
    def test_first_message_creates_contact_and_lead(self):
        hooks = self.receive(make_update(1, "Hello, do you have gift sets?"))
        lead = self.leads()
        self.assertEqual(len(lead), 1)
        partner = lead.partner_id
        self.assertEqual(partner.name, "Ann Tester")
        self.assertEqual(partner.gateway_channel_ids.gateway_token, str(TG_USER))
        self.assertEqual(partner.gateway_channel_ids.gateway_id, self.gateway)
        self.assertEqual(lead.company_id, self.company)
        self.assertFalse(lead.user_id)
        self.assertEqual(lead.source_id, self.env.ref("ohb_bot.utm_source_telegram"))
        self.assertEqual(lead.ohb_bot_dialog_mode, "bot")
        chat = lead.ohb_bot_channel_id
        self.assertEqual(chat.gateway_id, self.gateway)
        self.assertEqual(chat.gateway_channel_token, str(TG_USER))
        self.assertIn(partner, chat.channel_member_ids.partner_id)
        self.assertFalse(chat.channel_member_ids.guest_id)
        mirrored = self.customer_messages(lead)
        self.assertEqual(len(mirrored), 1)
        self.assertIn("gift sets", mirrored.body)
        chat_message = chat.message_ids.filtered(lambda m: m.author_id == partner)
        self.assertEqual(chat_message.gateway_message_id, mirrored)
        self.assertEqual(hooks, [{"lead_id": lead.id, "message_id": mirrored.id}])

    def test_lead_goes_to_the_first_sales_team(self):
        team = self.env["crm.team"].create({"name": "OHB first team", "sequence": -1000})
        self.receive(make_update(1, "Hello"))
        self.assertEqual(self.leads().team_id, team)

    def test_second_message_reuses_the_lead(self):
        self.receive(make_update(1, "Hello"))
        lead = self.leads()
        first = self.customer_messages(lead)
        hooks = self.receive(make_update(2, "What is the price?"))
        self.assertEqual(self.leads(), lead)
        self.assertEqual(
            self.env["res.partner.gateway.channel"].search_count(
                [("gateway_id", "=", self.gateway.id), ("gateway_token", "=", str(TG_USER))]
            ),
            1,
        )
        second = self.customer_messages(lead) - first
        self.assertEqual(len(second), 1)
        self.assertIn("price", second.body)
        self.assertEqual(hooks, [{"lead_id": lead.id, "message_id": second.id}])

    def test_start_command_creates_the_lead(self):
        hooks = self.receive(make_update(1, "/start"))
        lead = self.leads()
        self.assertEqual(len(lead), 1)
        start = self.customer_messages(lead)
        self.assertEqual(len(start), 1)
        self.assertEqual(hooks, [{"lead_id": lead.id, "message_id": start.id}])
        self.receive(make_update(2, "Hello"))
        self.assertEqual(self.leads(), lead)

    def test_new_lead_after_won(self):
        self.receive(make_update(1, "Hello"))
        old = self.leads()
        old.action_set_won()
        hooks = self.receive(make_update(2, "I need another one"))
        new = self.leads() - old
        self.assertEqual(len(new), 1)
        self.assertEqual(new.partner_id, old.partner_id)
        self.assertEqual(new.ohb_bot_channel_id, old.ohb_bot_channel_id)
        self.assertEqual(new.ohb_bot_dialog_mode, "bot")
        self.assertEqual(old.won_status, "won")
        self.assertFalse(self.customer_messages(old).filtered(lambda m: "another" in m.body))
        mirrored = self.customer_messages(new)
        self.assertEqual(len(mirrored), 1)
        self.assertEqual(hooks, [{"lead_id": new.id, "message_id": mirrored.id}])

    def test_new_lead_after_lost(self):
        self.receive(make_update(1, "Hello"))
        old = self.leads()
        old.action_set_lost()
        self.assertFalse(old.active)
        hooks = self.receive(make_update(2, "Hello again"))
        new = self.leads().filtered("active")
        self.assertEqual(len(new), 1)
        self.assertNotEqual(new, old)
        self.assertEqual(new.partner_id, old.partner_id)
        self.assertEqual(hooks, [{"lead_id": new.id, "message_id": self.customer_messages(new).id}])
        self.receive(make_update(3, "Price?"))
        self.assertEqual(self.leads().filtered("active"), new)

    def test_partner_language_from_telegram(self):
        self.env["res.lang"]._activate_lang("ru_RU")
        self.receive(make_update(1, "Hello", language_code="ru"))
        self.assertEqual(self.leads().partner_id.lang, "ru_RU")

    def test_partner_language_unknown_code_is_ignored(self):
        self.receive(make_update(1, "Hello", user_id=777, language_code="xx"))
        partner = self.leads().partner_id
        self.assertTrue(partner)
        self.assertNotEqual(partner.lang, "xx")
        self.assertIn(partner.lang, [code for code, _name in self.env["res.lang"].get_installed()])

    def test_photo_caption_and_attachment_are_mirrored(self):
        hooks = self.receive(make_update(1, "", photo_caption="Is this in stock?"))
        lead = self.leads()
        mirrored = self.customer_messages(lead)
        self.assertEqual(len(mirrored), 1)
        self.assertIn("Is this in stock?", mirrored.body)
        self.assertEqual(len(mirrored.attachment_ids), 1)
        self.assertEqual(hooks, [{"lead_id": lead.id, "message_id": mirrored.id}])

    def test_gateway_without_flag_is_untouched(self):
        hooks = self.receive(make_update(1, "Hello", user_id=777), gateway=self.plain_gateway)
        self.assertEqual(hooks, [])
        self.assertFalse(
            self.env["crm.lead"].search(
                [("ohb_bot_channel_id.gateway_id", "=", self.plain_gateway.id)]
            )
        )
        self.assertFalse(
            self.env["res.partner.gateway.channel"].search(
                [("gateway_id", "=", self.plain_gateway.id)]
            )
        )
        self.assertTrue(self.env["mail.guest"].search([("gateway_id", "=", self.plain_gateway.id)]))

    def test_lead_error_never_breaks_the_update(self):
        with (
            patch.object(self.Service, "_ohb_bot_lead_vals", side_effect=ValueError("boom")),
            mute_logger("odoo.addons.ohb_bot.models.mail_gateway_telegram"),
        ):
            hooks = self.receive(make_update(1, "Hello"))
        self.assertEqual(hooks, [])
        self.assertFalse(self.leads())
        chat = self.env["discuss.channel"].search([("gateway_id", "=", self.gateway.id)])
        self.assertTrue(chat.message_ids.filtered(lambda m: "Hello" in (m.body or "")))

    def test_reply_to_a_bot_answer_is_mirrored_once(self):
        self.receive(make_update(1, "Hello"))
        lead = self.leads()
        chat = lead.ohb_bot_channel_id
        message_id, send = self.bot_reply(lead, "Hello! How can I help?")
        self.assertTrue(message_id)
        send.assert_called_once()
        notification = send.call_args.args[1]
        self.assertEqual(notification.gateway_channel_id, chat)
        self.assertEqual(notification.mail_message_id.gateway_message_id.id, message_id)
        notification.sudo().gateway_message_id = "9001"
        hooks = self.receive(make_update(3, "Yes, please", reply_to=9001))
        replies = self.customer_messages(lead).filtered(lambda m: "Yes, please" in m.body)
        self.assertEqual(len(replies), 1)
        self.assertEqual(hooks, [{"lead_id": lead.id, "message_id": replies.id}])
