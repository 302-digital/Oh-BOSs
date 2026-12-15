from markupsafe import Markup

from odoo import fields
from odoo.tests import new_test_user, tagged

from .common import OhbBotCase, make_update

SUMMARY_EN = "Customer is waiting for an answer"
SUMMARY_RU = (
    "Клиент ждёт "
    "ответа"
)


@tagged("post_install", "-at_install")
class TestHandover(OhbBotCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.lang"]._activate_lang("ru_RU")
        cls.operator_a = new_test_user(
            cls.env,
            login="ohb_test_operator_a",
            groups="base.group_user,ohb_bot.group_operator",
        )
        cls.operator_b = new_test_user(
            cls.env,
            login="ohb_test_operator_b",
            groups="base.group_user,ohb_bot.group_operator",
            lang="ru_RU",
        )

    def _lead(self):
        self.receive(make_update(1, "Hello"))
        self.receive(make_update(2, "I want to return my order"))
        return self.leads()

    def _todos(self, lead, user):
        return lead.activity_ids.filtered(
            lambda a: a.user_id == user
            and a.activity_type_id == self.env.ref("mail.mail_activity_data_todo")
        )

    def test_handover_to_operators(self):
        lead = self._lead()
        self.assertTrue(lead.with_user(self.bot_user).ohb_bot_handover(reason="return"))
        self.assertEqual(lead.ohb_bot_dialog_mode, "operator")
        self.assertEqual(lead.user_id, self.operator_a)
        self.assertIn(self.operator_a.partner_id, lead.message_partner_ids)
        self.assertIn(self.operator_b.partner_id, lead.message_partner_ids)
        today = fields.Date.context_today(lead)
        for operator, summary in ((self.operator_a, SUMMARY_EN), (self.operator_b, SUMMARY_RU)):
            todo = self._todos(lead, operator)
            self.assertEqual(len(todo), 1)
            self.assertEqual(todo.date_deadline, today)
            self.assertEqual(todo.summary, summary)
            self.assertIn("I want to return my order", str(todo.note))
        message_id, send = self.bot_reply(lead, "Still here")
        self.assertFalse(message_id)
        send.assert_not_called()

    def test_handover_note_is_escaped(self):
        lead = self._lead()
        lead.message_post(
            body=Markup("<p>a &lt;b&gt; c</p>"),
            author_id=lead.partner_id.id,
            message_type="comment",
            subtype_xmlid="mail.mt_comment",
        )
        lead.with_user(self.bot_user).ohb_bot_handover()
        note = str(self._todos(lead, self.operator_a).note)
        self.assertIn("a &lt;b&gt; c", note)
        self.assertNotIn("<b>", note)

    def test_handover_keeps_existing_salesperson(self):
        lead = self._lead()
        salesperson = new_test_user(
            self.env, login="ohb_test_sales", groups="sales_team.group_sale_salesman_all_leads"
        )
        lead.user_id = salesperson
        lead.with_user(self.bot_user).ohb_bot_handover()
        self.assertEqual(lead.user_id, salesperson)

    def test_handover_is_idempotent(self):
        lead = self._lead()
        bot_lead = lead.with_user(self.bot_user)
        self.assertTrue(bot_lead.ohb_bot_handover())
        self.assertTrue(bot_lead.ohb_bot_handover())
        self.assertEqual(len(self._todos(lead, self.operator_a)), 1)
        self.assertEqual(len(self._todos(lead, self.operator_b)), 1)

    def test_handover_falls_back_to_the_sales_team(self):
        group = self.env.ref("ohb_bot.group_operator")
        group.write({"user_ids": [(3, self.operator_a.id), (3, self.operator_b.id)]})
        self.assertFalse(group.all_user_ids)
        member = new_test_user(
            self.env, login="ohb_test_member", groups="sales_team.group_sale_salesman_all_leads"
        )
        team = self.env["crm.team"].create({"name": "OHB fallback team"})
        team.member_ids = member
        lead = self._lead()
        lead.team_id = team
        self.assertTrue(lead.with_user(self.bot_user).ohb_bot_handover())
        self.assertEqual(lead.user_id, member)
        self.assertEqual(len(self._todos(lead, member)), 1)
        self.assertIn(member.partner_id, lead.message_partner_ids)

    def test_handover_without_anybody_only_logs(self):
        group = self.env.ref("ohb_bot.group_operator")
        group.write({"user_ids": [(3, self.operator_a.id), (3, self.operator_b.id)]})
        lead = self._lead()
        lead.team_id = self.env["crm.team"].create({"name": "OHB empty team"})
        with self.assertLogs("odoo.addons.ohb_bot.models.crm_lead", "WARNING"):
            self.assertTrue(lead.with_user(self.bot_user).ohb_bot_handover())
        self.assertEqual(lead.ohb_bot_dialog_mode, "operator")
        self.assertFalse(lead.activity_ids)

    def test_handover_needs_a_chat(self):
        lead = self.env["crm.lead"].create({"name": "No chat"})
        self.assertFalse(lead.with_user(self.bot_user).ohb_bot_handover())
        self.assertEqual(lead.ohb_bot_dialog_mode, "bot")
