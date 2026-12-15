from __future__ import annotations

import argparse
import logging
import sys

from . import __version__
from .bot import Bot
from .config import Settings
from .odoo import Odoo, OdooError
from .profile import ContextError

_logger = logging.getLogger("ohb_bot")


def _logging(level: str) -> None:
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _odoo(settings: Settings) -> Odoo:
    odoo = Odoo(settings.odoo_url, settings.odoo_db, settings.odoo_api_key, user_agent="ohb-bot")
    odoo.authenticate()
    return odoo


def report(bot: Bot, lead_id: int) -> str:
    ctx = bot.context(lead_id)
    system = bot.system(ctx, bot.catalog.read(ctx), bot.wiki(ctx))
    names = ["RULES", "WIKI", "CATALOG"] if ctx.wiki else ["RULES", "CATALOG"]
    parts, sizes = [], []
    for name, block in zip(names, system, strict=True):
        text = block["text"]
        sizes.append(f"{name}: {len(text)} chars, ~{len(text) // 3} tokens")
        parts.append(f"===== {name} =====\n{text}")
    total = sum(len(b["text"]) for b in system)
    sizes.append(f"TOTAL: {total} chars, ~{total // 3} tokens; catalog source: {bot.catalog.mode}")
    return "\n\n".join(parts) + "\n\n===== SIZES =====\n" + "\n".join(sizes)


def context_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="ohb-bot context",
        description="Print the system blocks the bot would send for a lead. Reads only.",
    )
    parser.add_argument("--lead", type=int, required=True)
    args = parser.parse_args(argv)
    settings = Settings.from_env().check(serve=False)
    _logging("WARNING")
    try:
        print(report(Bot(settings, _odoo(settings)), args.lead))
    except (OdooError, ContextError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def serve() -> int:
    import uvicorn

    from .ai import AnthropicClient
    from .server import create_app

    settings = Settings.from_env().check(serve=True)
    _logging(settings.log_level)
    try:
        odoo = _odoo(settings)
    except OdooError as exc:
        _logger.error("cannot connect to Odoo at %s: %s", settings.odoo_url, exc)
        return 2
    ai = None if settings.dry_run else AnthropicClient(settings.llm_api_key, settings.llm_base_url)
    _logger.info(
        "ohb-bot %s connected to %s as uid=%s; model=%s dry_run=%s",
        __version__,
        settings.odoo_url,
        odoo.uid,
        settings.model,
        settings.dry_run,
    )
    app = create_app(settings, Bot(settings, odoo, ai))
    uvicorn.run(
        app,
        host=settings.listen_host,
        port=settings.listen_port,
        log_level=settings.log_level.lower(),
        access_log=False,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["context"]:
        return context_command(argv[1:])
    if argv[:1] in (["serve"], []):
        return serve()
    print("usage: ohb-bot [serve] | ohb-bot context --lead ID", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
