import asyncio
import contextlib
from unittest.mock import MagicMock, patch

import telegram

from odoo.tests import TransactionCase, new_test_user

from odoo.addons.ohb_bot.models import crm_lead as crm_lead_module

TG_USER = 555000111
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
PUBLIC_URL = "https://shop.example.com"
EXTRA_HOST = "cdn.example.org"


class FakeFile:
    async def download_as_bytearray(self):
        return bytearray(PNG)


class FakeBot(telegram.Bot):
    async def get_file(self, *args, **kwargs):
        return FakeFile()


class FakeChat:
    def __init__(self):
        self.sent = []

    async def send_message(self, text, parse_mode=None):
        self.sent.append((text, parse_mode))
        return MagicMock(id=len(self.sent))


class RefusingChat(FakeChat):
    async def send_message(self, text, parse_mode=None):
        if parse_mode == "HTML":
            raise telegram.error.BadRequest("Can't parse entities: unsupported start tag")
        return await super().send_message(text, parse_mode=parse_mode)


class FakeSendBot:
    def __init__(self, chat):
        self.chat = chat

    async def initialize(self):
        return None

    async def get_chat(self, chat_id):
        return self.chat


def make_update(
    message_id, text, user_id=TG_USER, reply_to=None, photo_caption=None, language_code="en"
):
    chat = {"id": user_id, "first_name": "Ann", "last_name": "Tester", "type": "private"}
    message = {
        "message_id": message_id,
        "from": {
            "id": user_id,
            "is_bot": False,
            "first_name": "Ann",
            "last_name": "Tester",
            "language_code": language_code,
        },
        "chat": chat,
        "date": 1765400000 + message_id,
        "text": text,
    }
    if photo_caption is not None:
        del message["text"]
        message["photo"] = [
            {
                "file_id": f"f{message_id}",
                "file_unique_id": f"u{message_id}",
                "width": 10,
                "height": 10,
                "file_size": len(PNG),
            }
        ]
        message["caption"] = photo_caption
    elif text.startswith("/"):
        message["entities"] = [
            {"type": "bot_command", "offset": 0, "length": len(text.split()[0])}
        ]
    if reply_to:
        message["reply_to_message"] = {
            "message_id": reply_to,
            "chat": chat,
            "date": 1765400000,
            "from": {"id": 1, "is_bot": True, "first_name": "bot"},
            "text": "answer",
        }
    return {"update_id": message_id, "message": message}


class OhbBotCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.webhook_user = new_test_user(
            cls.env,
            login="ohb_test_webhook",
            groups="base.group_user,mail_gateway.gateway_user",
        )
        cls.bot_user = cls.env.ref("ohb_bot.user_bot")
        cls.gateway = cls.env["mail.gateway"].create(
            {
                "name": "OHB test Telegram",
                "gateway_type": "telegram",
                "token": "123456:OHB-TEST-A",
                "webhook_user_id": cls.webhook_user.id,
                "ohb_bot_enabled": True,
            }
        )
        cls.plain_gateway = cls.env["mail.gateway"].create(
            {
                "name": "OHB test plain Telegram",
                "gateway_type": "telegram",
                "token": "654321:OHB-TEST-B",
                "webhook_user_id": cls.webhook_user.id,
            }
        )
        params = cls.env["ir.config_parameter"].sudo()
        params.set_param(crm_lead_module.PARAM_URL, "http://bot.example.com/hooks/lead")
        params.set_param(crm_lead_module.PARAM_TOKEN, "test-token")
        params.set_param(crm_lead_module.PARAM_PUBLIC_URL, PUBLIC_URL)
        params.set_param(crm_lead_module.PARAM_LINK_HOSTS, EXTRA_HOST)
        cls.Service = type(cls.env["mail.gateway.telegram"])

    def setUp(self):
        super().setUp()
        patcher = patch.object(self.Service, "_send")
        patcher.start()
        self.addCleanup(patcher.stop)

    @contextlib.contextmanager
    def capture_webhooks(self):
        postcommit = self.env.cr.postcommit
        callbacks_class = type(postcommit)
        original, queued = callbacks_class.add, []

        def add(callbacks, func):
            if callbacks is postcommit and getattr(func, "func", None) is (
                crm_lead_module._post_webhook
            ):
                queued.append(func)
                return None
            return original(callbacks, func)

        with patch.object(callbacks_class, "add", add):
            yield queued

    def receive(self, payload, gateway=None):
        gateway = gateway or self.gateway
        service = (
            self.env["mail.gateway.telegram"]
            .with_user(gateway.webhook_user_id)
            .with_context(no_gateway_notification=True)
        )
        with (
            patch.object(
                self.Service, "_get_telegram_bot", lambda _self, token=False: FakeBot(token)
            ),
            self.capture_webhooks() as queued,
        ):
            service._receive_update(service.env["mail.gateway"].sudo().browse(gateway.id), payload)
        return [func.args[2] for func in queued]

    def leads(self):
        return (
            self.env["crm.lead"]
            .with_context(active_test=False)
            .search([("ohb_bot_channel_id.gateway_id", "=", self.gateway.id)])
        )

    def customer_messages(self, lead):
        return lead.message_ids.filtered(
            lambda m: m.message_type == "comment" and m.author_id == lead.partner_id
        )

    def telegram_text(self, notification, tg_chat=None):
        tg_chat = tg_chat or FakeChat()
        gateway = notification.sudo().gateway_channel_id.gateway_id
        with patch.object(
            self.Service, "_get_telegram_bot", lambda _self, token=False: FakeSendBot(tg_chat)
        ):
            asyncio.run(
                self.env["mail.gateway.telegram"]._send_telegram(
                    gateway, notification, parse_mode="HTML"
                )
            )
        self.assertEqual(len(tg_chat.sent), 1)
        return tg_chat.sent[0]

    def bot_reply(self, lead, text):
        with patch.object(self.Service, "_send") as send:
            message_id = lead.with_user(self.bot_user).ohb_bot_reply(text)
        return message_id, send
