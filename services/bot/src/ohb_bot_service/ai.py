from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

COMPLETE_STOP_REASONS = ("end_turn", "stop_sequence")


@dataclass(frozen=True)
class AIResponse:
    text: str
    stop_reason: str | None
    model: str
    usage: Any = field(default=None)

    @property
    def complete(self) -> bool:
        return self.stop_reason in COMPLETE_STOP_REASONS


class AIClient(Protocol):
    def create(
        self,
        *,
        model: str,
        max_tokens: int,
        system: list[dict],
        messages: list[dict],
        effort: str | None = None,
    ) -> AIResponse: ...


class AnthropicClient:
    def __init__(self, api_key: str, base_url: str | None = None, timeout: float = 120.0):
        import anthropic

        self._client = anthropic.Anthropic(
            api_key=api_key, base_url=base_url or None, timeout=timeout
        )

    def create(
        self,
        *,
        model: str,
        max_tokens: int,
        system: list[dict],
        messages: list[dict],
        effort: str | None = None,
    ) -> AIResponse:
        kwargs: dict[str, Any] = {}
        if effort:
            kwargs["output_config"] = {"effort": effort}
        response = self._client.messages.create(
            model=model, max_tokens=max_tokens, system=system, messages=messages, **kwargs
        )
        text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
        return AIResponse(
            text=text,
            stop_reason=response.stop_reason,
            model=getattr(response, "model", None) or model,
            usage=response.usage,
        )
