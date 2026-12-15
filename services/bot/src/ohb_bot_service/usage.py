from __future__ import annotations

import logging

_logger = logging.getLogger("ohb_bot")
KEYS = ("input", "output", "cache_read", "cache_write")


def counts(usage) -> dict[str, int]:
    def get(name: str) -> int:
        value = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, 0)
        return int(value or 0)

    return {
        "input": get("input_tokens"),
        "output": get("output_tokens"),
        "cache_read": get("cache_read_input_tokens"),
        "cache_write": get("cache_creation_input_tokens"),
    }


def cost(prices: dict, model: str, n: dict[str, int]) -> float | None:
    unit = prices.get(model)
    if not isinstance(unit, dict):
        return None
    try:
        return sum(n[k] * float(unit.get(k, 0) or 0) for k in KEYS) / 1e6
    except (TypeError, ValueError):
        return None


def log_usage(prices: dict, lead_id: int, model: str, usage) -> dict:
    n = counts(usage)
    line = (
        f"OHB_BOT_USAGE lead={lead_id} model={model} input={n['input']} output={n['output']} "
        f"cache_read={n['cache_read']} cache_write={n['cache_write']}"
    )
    if prices:
        usd = cost(prices, model, n)
        if usd is None:
            _logger.warning("OHB_BOT_PRICES has no usable entry for model %s", model)
        else:
            line += f" usd={usd:.6f}"
            n = {**n, "usd": usd}
    _logger.info(line)
    return n
