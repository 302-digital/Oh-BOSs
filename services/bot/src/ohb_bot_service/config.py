from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default) or default


def _int(name: str, default: int) -> int:
    raw = _env(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be an integer, got {raw!r}") from None


def _llm_key() -> str:
    key = _env("OHB_BOT_LLM_API_KEY").strip()
    path = _env("OHB_BOT_LLM_API_KEY_FILE")
    if not key and path:
        try:
            key = Path(path).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise SystemExit(f"OHB_BOT_LLM_API_KEY_FILE: cannot read {path}: {exc}") from None
    return key


def _prices() -> dict:
    raw = _env("OHB_BOT_PRICES")
    if not raw:
        return {}
    try:
        prices = json.loads(raw)
    except ValueError:
        raise SystemExit("OHB_BOT_PRICES is not valid JSON") from None
    if not isinstance(prices, dict):
        raise SystemExit("OHB_BOT_PRICES must be a JSON object keyed by model id")
    return prices


@dataclass(frozen=True)
class Settings:
    odoo_url: str = ""
    odoo_db: str = ""
    odoo_api_key: str = ""
    webhook_token: str = ""
    llm_api_key: str = ""
    llm_base_url: str = ""
    model: str = "claude-haiku-5-5"
    effort: str = "low"
    max_tokens: int = 4000
    dry_run: bool = False
    history_limit: int = 30
    catalog_limit: int = 300
    catalog_max_chars: int = 200000
    wiki_max_chars: int = 45000
    catchup_hours: int = 24
    catchup_minutes: int = 5
    max_attempts: int = 3
    listen_host: str = "0.0.0.0"  # noqa: S104
    listen_port: int = 8080
    log_level: str = "INFO"
    prices: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            odoo_url=_env("OHB_BOT_ODOO_URL"),
            odoo_db=_env("OHB_BOT_ODOO_DB"),
            odoo_api_key=_env("OHB_BOT_ODOO_API_KEY"),
            webhook_token=_env("OHB_BOT_WEBHOOK_TOKEN"),
            llm_api_key=_llm_key(),
            llm_base_url=_env("OHB_BOT_LLM_BASE_URL"),
            model=_env("OHB_BOT_MODEL", cls.model),
            effort=os.environ.get("OHB_BOT_EFFORT", cls.effort).strip(),
            max_tokens=_int("OHB_BOT_MAX_TOKENS", cls.max_tokens),
            dry_run=_env("OHB_BOT_DRY_RUN", "0").strip().lower() in ("1", "true", "yes"),
            history_limit=_int("OHB_BOT_HISTORY_LIMIT", cls.history_limit),
            catalog_limit=_int("OHB_BOT_CATALOG_LIMIT", cls.catalog_limit),
            catalog_max_chars=_int("OHB_BOT_CATALOG_MAX_CHARS", cls.catalog_max_chars),
            wiki_max_chars=_int("OHB_BOT_WIKI_MAX_CHARS", cls.wiki_max_chars),
            catchup_hours=_int("OHB_BOT_CATCHUP_HOURS", cls.catchup_hours),
            catchup_minutes=_int("OHB_BOT_CATCHUP_MINUTES", cls.catchup_minutes),
            max_attempts=_int("OHB_BOT_MAX_ATTEMPTS", cls.max_attempts),
            listen_host=_env("OHB_BOT_LISTEN_HOST", cls.listen_host),
            listen_port=_int("OHB_BOT_LISTEN_PORT", cls.listen_port),
            log_level=_env("OHB_BOT_LOG_LEVEL", cls.log_level).upper(),
            prices=_prices(),
        )

    def missing(self, serve: bool = True) -> list[str]:
        out = [
            name
            for name, value in (
                ("OHB_BOT_ODOO_URL", self.odoo_url),
                ("OHB_BOT_ODOO_API_KEY", self.odoo_api_key),
            )
            if not value
        ]
        if serve and not self.webhook_token:
            out.append("OHB_BOT_WEBHOOK_TOKEN")
        if serve and not self.dry_run and not self.llm_api_key:
            out.append("OHB_BOT_LLM_API_KEY or OHB_BOT_LLM_API_KEY_FILE (or OHB_BOT_DRY_RUN=1)")
        return out

    def check(self, serve: bool = True) -> Settings:
        missing = self.missing(serve)
        if missing:
            raise SystemExit("missing environment variables: " + ", ".join(missing))
        return self
