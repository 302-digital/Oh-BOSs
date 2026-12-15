import pytest
from conftest import BOT_PARTNER, CUSTOMER, LEAD, TOKEN, FakeAI, FakeOdoo, make_bot, settings
from fastapi.testclient import TestClient

from ohb_bot_service.server import Runner, create_app


class RecordingBot:
    def __init__(self, fail=0, pending=()):
        self.handled, self.fail, self._pending = [], fail, list(pending)

    def handle(self, lead_id, message_id):
        self.handled.append((lead_id, message_id))
        if self.fail:
            self.fail -= 1
            raise RuntimeError("model overloaded")
        return "answered"

    def pending(self, hours):
        return list(self._pending)


def client(bot=None, **over):
    return TestClient(create_app(settings(**over), bot or RecordingBot(), catch_up=False))


def test_healthz():
    res = client(dry_run=True).get("/healthz")
    assert res.status_code == 200 and res.json()["dry_run"] is True


@pytest.mark.parametrize("headers", [{}, {"X-OHB-Bot-Token": "wrong"}, {"X-Other": TOKEN}])
def test_webhook_rejects_a_missing_or_wrong_token(headers):
    bot = RecordingBot()
    res = client(bot).post("/hooks/lead", json={"lead_id": 1, "message_id": 2}, headers=headers)
    assert res.status_code == 401 and bot.handled == []


def test_webhook_rejects_everything_when_no_token_is_configured():
    res = client(webhook_token="").post(
        "/hooks/lead", json={"lead_id": 1, "message_id": 2}, headers={"X-OHB-Bot-Token": ""}
    )
    assert res.status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[1, 2]",
        b'{"lead_id": 1}',
        b'{"lead_id": "1", "message_id": 2}',
        b'{"lead_id": true, "message_id": 2}',
        b'{"lead_id": 0, "message_id": 2}',
        b'{"lead_id": 1.0, "message_id": 2}',
        b'{"lead_id": 1, "message_id": 2, "pad": "' + b"x" * 5000 + b'"}',
    ],
)
def test_webhook_validates_the_body_strictly(body):
    bot = RecordingBot()
    res = client(bot).post(
        "/hooks/lead",
        content=body,
        headers={"X-OHB-Bot-Token": TOKEN, "Content-Type": "application/json"},
    )
    assert res.status_code == 400 and bot.handled == []


def test_webhook_accepts_and_handles_in_the_background():
    bot = RecordingBot()
    res = client(bot).post(
        "/hooks/lead", json={"lead_id": 7, "message_id": 101}, headers={"X-OHB-Bot-Token": TOKEN}
    )
    assert res.status_code == 202 and res.json() == {"ok": True}
    assert bot.handled == [(7, 101)]


def test_success_is_remembered_and_never_handled_twice():
    bot = RecordingBot()
    runner = Runner(bot, settings())
    assert runner.run(1, 2) == "answered"
    assert runner.run(1, 2) is None
    assert bot.handled == [(1, 2)]


def test_failures_are_retried_up_to_the_attempt_cap():
    bot = RecordingBot(fail=10)
    runner = Runner(bot, settings(max_attempts=3))
    for _ in range(5):
        runner.run(1, 2)
    assert bot.handled == [(1, 2)] * 3


def test_failure_then_success_is_done():
    bot = RecordingBot(fail=1)
    runner = Runner(bot, settings())
    assert runner.run(1, 2) is None
    assert runner.run(1, 2) == "answered"
    assert runner.run(1, 2) is None
    assert len(bot.handled) == 2


def test_catch_up_runs_every_pending_message_once():
    bot = RecordingBot(pending=[(1, 10), (2, 20)])
    runner = Runner(bot, settings())
    assert runner.catch_up() == 2
    runner.catch_up()
    assert bot.handled == [(1, 10), (2, 20)]


def test_catch_up_survives_a_failing_read():
    class Broken(RecordingBot):
        def pending(self, hours):
            raise RuntimeError("odoo down")

    assert Runner(Broken(), settings()).catch_up() == 0


def test_pending_selects_open_bot_leads_whose_last_comment_is_the_customers():
    bot, odoo, _ = make_bot()
    other = dict(odoo.lead, id=8, ohb_bot_dialog_mode="operator")
    answered = dict(odoo.lead, id=9)
    won = dict(odoo.lead, id=10, won_status="won")
    no_chat = dict(odoo.lead, id=11, ohb_bot_channel_id=False)
    odoo.leads += [other, answered, won, no_chat]
    mine = odoo.say("hello")
    for lead in (other, answered, won, no_chat):
        odoo.say("hi", author=CUSTOMER)
        odoo.messages[-1]["res_id"] = lead["id"]
    odoo.say("answer", author=BOT_PARTNER)
    odoo.messages[-1]["res_id"] = answered["id"]
    odoo.say("internal note after the customer", author=BOT_PARTNER, subtype=2)
    assert bot.pending(24) == [(LEAD, mine)]


def test_catch_up_answers_through_the_real_bot():
    odoo = FakeOdoo()
    mid = odoo.say("Hello?")
    bot, _, ai = make_bot(odoo, FakeAI("Hi there!\n#lang en"))
    runner = Runner(bot, bot.s)
    assert runner.catch_up() == 1
    assert odoo.last()["body"] == "<p>Hi there!</p>"
    assert runner.catch_up() == 0
    assert len(ai.requests) == 1 and mid > 0
