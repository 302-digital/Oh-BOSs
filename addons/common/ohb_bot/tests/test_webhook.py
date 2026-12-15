from unittest.mock import MagicMock, patch

import requests

from odoo.tests import tagged

from odoo.addons.ohb_bot.models import crm_lead as crm_lead_module

from .common import OhbBotCase, make_update

POST = "odoo.addons.ohb_bot.models.crm_lead.requests.post"


@tagged("post_install", "-at_install")
class TestWebhook(OhbBotCase):
    def test_payload_and_header_after_commit_only(self):
        with patch(POST, return_value=MagicMock(status_code=202)) as post:
            hooks = self.receive(make_update(1, "Hello"))
        post.assert_not_called()
        lead = self.leads()
        message = self.customer_messages(lead)
        self.assertEqual(hooks, [{"lead_id": lead.id, "message_id": message.id}])
        with self.capture_webhooks() as queued:
            self.assertTrue(lead._ohb_bot_notify(message))
        self.assertEqual(len(queued), 1)
        with patch(POST, return_value=MagicMock(status_code=202)) as post:
            queued[0]()
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], "http://bot.example.com/hooks/lead")
        self.assertEqual(
            post.call_args.kwargs["json"], {"lead_id": lead.id, "message_id": message.id}
        )
        self.assertEqual(post.call_args.kwargs["headers"], {"X-OHB-Bot-Token": "test-token"})
        self.assertEqual(post.call_args.kwargs["timeout"], (2, 3))

    def test_not_sent_without_url(self):
        self.env["ir.config_parameter"].sudo().set_param(crm_lead_module.PARAM_URL, False)
        self.assertEqual(self.receive(make_update(1, "Hello")), [])
        self.assertEqual(len(self.leads()), 1)

    def test_not_sent_without_token(self):
        self.env["ir.config_parameter"].sudo().set_param(crm_lead_module.PARAM_TOKEN, False)
        self.assertEqual(self.receive(make_update(1, "Hello")), [])
        self.assertEqual(len(self.leads()), 1)

    def test_not_sent_in_operator_mode_or_won(self):
        self.receive(make_update(1, "Hello"))
        lead = self.leads()
        lead.ohb_bot_dialog_mode = "operator"
        self.assertEqual(self.receive(make_update(2, "Hello?")), [])
        lead.ohb_bot_dialog_mode = "bot"
        message = self.customer_messages(lead)[:1]
        lead.action_set_won()
        self.assertFalse(lead._ohb_bot_notify(message))

    def test_failure_is_only_logged(self):
        payload = {"lead_id": 1, "message_id": 2}
        with (
            patch(POST, side_effect=requests.ConnectionError("down")),
            self.assertLogs("odoo.addons.ohb_bot.models.crm_lead", "WARNING") as logs,
        ):
            crm_lead_module._post_webhook("http://bot.example.com/x", "t", payload)
        self.assertIn("ConnectionError", logs.output[0])
        with (
            patch(POST, return_value=MagicMock(status_code=500)),
            self.assertLogs("odoo.addons.ohb_bot.models.crm_lead", "WARNING"),
        ):
            crm_lead_module._post_webhook("http://bot.example.com/x", "t", payload)
