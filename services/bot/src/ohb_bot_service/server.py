from __future__ import annotations

import hmac
import json
import logging
import threading
import time

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request

from . import __version__
from .bot import Bot
from .config import Settings
from .dedup import Dedup

_logger = logging.getLogger("ohb_bot")
MAX_BODY = 4096


class Runner:
    def __init__(self, bot: Bot, settings: Settings):
        self.bot = bot
        self.s = settings
        self.done = Dedup()
        self.attempts: dict[tuple[int, int], int] = {}
        self.lock = threading.Lock()

    def run(self, lead_id: int, message_id: int) -> str | None:
        key = (lead_id, message_id)
        with self.lock:
            if key in self.done or self.attempts.get(key, 0) >= self.s.max_attempts:
                return None
            if len(self.attempts) > 2000:
                self.attempts.clear()
            self.attempts[key] = self.attempts.get(key, 0) + 1
            try:
                outcome = self.bot.handle(lead_id, message_id)
            except Exception:
                _logger.exception(
                    "lead %s message %s failed (attempt %s of %s)",
                    lead_id,
                    message_id,
                    self.attempts[key],
                    self.s.max_attempts,
                )
                return None
            self.done.first_time(key)
            self.attempts.pop(key, None)
            return outcome

    def catch_up(self) -> int:
        try:
            pending = self.bot.pending(self.s.catchup_hours)
        except Exception:
            _logger.exception("catch-up: reading pending leads failed")
            return 0
        for lead_id, message_id in pending:
            self.run(lead_id, message_id)
        if pending:
            _logger.info("catch-up: %s unanswered message(s) handled", len(pending))
        return len(pending)

    def loop(self) -> None:
        while True:
            self.catch_up()
            if self.s.catchup_minutes <= 0:
                return
            time.sleep(self.s.catchup_minutes * 60)


def create_app(settings: Settings, bot: Bot, catch_up: bool = True) -> FastAPI:
    app = FastAPI(title="ohb-bot", version=__version__, docs_url=None, redoc_url=None)
    runner = Runner(bot, settings)
    app.state.runner = runner
    if catch_up:
        threading.Thread(target=runner.loop, daemon=True, name="ohb-bot-catch-up").start()

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "version": __version__, "dry_run": settings.dry_run}

    @app.post("/hooks/lead", status_code=202)
    async def lead_hook(
        request: Request,
        background: BackgroundTasks,
        x_ohb_bot_token: str = Header(default=""),
    ):
        expected = settings.webhook_token.encode()
        if not expected or not hmac.compare_digest(x_ohb_bot_token.encode(), expected):
            raise HTTPException(status_code=401)
        raw = await request.body()
        if len(raw) > MAX_BODY:
            raise HTTPException(status_code=400, detail="body too large")
        try:
            event = json.loads(raw)
        except ValueError:
            raise HTTPException(status_code=400, detail="body is not JSON") from None
        if not isinstance(event, dict):
            raise HTTPException(status_code=400, detail="expected an object")
        lead_id, message_id = event.get("lead_id"), event.get("message_id")
        if not (type(lead_id) is int and type(message_id) is int and lead_id > 0 and message_id > 0):
            raise HTTPException(status_code=400, detail="expected {lead_id: int, message_id: int}")
        background.add_task(runner.run, lead_id, message_id)
        return {"ok": True}

    return app
