"""Best-effort token usage extraction from Gateway SSE streams."""

from __future__ import annotations

import json
from typing import Any


def _int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


class StreamUsageTracker:
    """Parse SSE chunks without changing the bytes forwarded to the client.

    Supported shapes:
    - OpenAI Chat Completions: the final chunk may carry ``usage``.
    - OpenAI Responses: ``response.completed`` carries ``response.usage``.
    - Anthropic Messages: ``message_start.message.usage.input_tokens`` and
      ``message_delta.usage.output_tokens``.
    - Gemini: chunks carry ``usageMetadata``.

    Usage values are usually cumulative, so we keep the maximum rather than summing.
    """

    def __init__(self) -> None:
        self.input_tokens = 0
        self.output_tokens = 0
        self.total_tokens = 0
        self.cached_tokens = 0
        self.reasoning_tokens = 0
        self._buffer = ""

    def feed(self, chunk: str) -> None:
        self._buffer += chunk.replace("\r\n", "\n")
        while "\n\n" in self._buffer:
            block, self._buffer = self._buffer.split("\n\n", 1)
            self._feed_block(block)

    def finish(self) -> None:
        if self._buffer.strip():
            self._feed_block(self._buffer)
        self._buffer = ""

    def usage(self) -> dict[str, int]:
        total = max(self.total_tokens, self.input_tokens + self.output_tokens)
        return {
            "prompt_tokens": self.input_tokens,
            "completion_tokens": self.output_tokens,
            "total_tokens": total,
            "cached_tokens": self.cached_tokens,
            "reasoning_tokens": self.reasoning_tokens,
        }

    def _feed_block(self, block: str) -> None:
        data_lines = [
            line[5:].strip()
            for line in block.splitlines()
            if line.startswith("data:")
        ]
        if not data_lines:
            return
        raw = "\n".join(data_lines).strip()
        if not raw or raw == "[DONE]":
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return
        if isinstance(payload, dict):
            self._update_from_payload(payload)

    def _update_from_payload(self, payload: dict[str, Any]) -> None:
        # Anthropic message_start / message_delta.
        message = payload.get("message")
        if isinstance(message, dict):
            self._update_usage(message.get("usage"))
        event_type = payload.get("type")
        if event_type == "message_delta":
            self._update_usage(payload.get("usage"))
        if event_type in {"response.completed", "response.done"}:
            response = payload.get("response")
            if isinstance(response, dict):
                self._update_usage(response.get("usage"))
        # OpenAI Chat and most compatible endpoints.
        self._update_usage(payload.get("usage"))
        # Gemini.
        self._update_usage(payload.get("usageMetadata"))

    def _update_usage(self, usage: Any) -> None:
        if not isinstance(usage, dict):
            return
        input_tokens = _int(
            usage.get("prompt_tokens")
            or usage.get("input_tokens")
            or usage.get("promptTokenCount")
        )
        output_tokens = _int(
            usage.get("completion_tokens")
            or usage.get("output_tokens")
            or usage.get("candidatesTokenCount")
        )
        total_tokens = _int(
            usage.get("total_tokens")
            or usage.get("totalTokenCount")
        )
        details = usage.get("prompt_tokens_details")
        cached_tokens = _int(
            usage.get("cached_tokens")
            or usage.get("cache_read_input_tokens")
            or usage.get("cache_read_tokens")
            or (details.get("cached_tokens") if isinstance(details, dict) else 0)
        )
        completion_details = usage.get("completion_tokens_details")
        reasoning_tokens = _int(
            usage.get("reasoning_tokens")
            or usage.get("thinking_tokens")
            or (
                completion_details.get("reasoning_tokens")
                if isinstance(completion_details, dict)
                else 0
            )
        )
        self.input_tokens = max(self.input_tokens, input_tokens)
        self.output_tokens = max(self.output_tokens, output_tokens)
        self.cached_tokens = max(self.cached_tokens, cached_tokens)
        self.reasoning_tokens = max(self.reasoning_tokens, reasoning_tokens)
        self.total_tokens = max(
            self.total_tokens,
            total_tokens,
            self.input_tokens + self.output_tokens,
        )
