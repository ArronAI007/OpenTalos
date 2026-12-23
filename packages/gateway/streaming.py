"""Helpers for translating canonical OpenAI Chat SSE streams to inbound protocols."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator
from typing import Any

from gateway.inbound_anthropic import AnthropicInboundStreamAdapter
from gateway.inbound_gemini import GeminiInboundStreamAdapter
from gateway.inbound_responses import ResponsesStreamAdapter
from gateway.upstream import GatewayUpstreamError


async def convert_chat_sse(
    source: AsyncIterator[str],
    *,
    protocol: str,
    requested_model: str,
) -> AsyncIterator[str]:
    if protocol == "openai-chat":
        try:
            async for chunk in source:
                marker = _guardrail_marker_from_chunk(chunk)
                if marker is not None:
                    yield _guardrail_error_for_protocol(protocol, marker)
                    return
                yield chunk
        finally:
            closer = getattr(source, "aclose", None)
            if callable(closer):
                with contextlib.suppress(Exception):
                    await closer()
        return

    adapter: Any
    if protocol == "openai-responses":
        adapter = ResponsesStreamAdapter(requested_model)
        for event in adapter.start():
            yield _responses_sse(event)
    elif protocol == "anthropic-messages":
        adapter = AnthropicInboundStreamAdapter(requested_model)
        for event_name, data in adapter.start():
            yield _anthropic_sse(event_name, data)
    elif protocol == "gemini":
        adapter = GeminiInboundStreamAdapter(requested_model)
    else:
        raise ValueError(f"unsupported inbound stream protocol: {protocol}")

    finish_reason: str | None = None
    try:
        async for event in _openai_events(source):
            if event is None:
                continue
            if "__opentalos_guardrail_error__" in event:
                info = event.get("__opentalos_guardrail_error__") or {}
                yield _guardrail_error_for_protocol(protocol, info if isinstance(info, dict) else {})
                return
            choice = (event.get("choices") or [{}])[0]
            finish_reason = choice.get("finish_reason") or finish_reason
            if protocol == "openai-responses":
                for translated in adapter.feed(event):
                    yield _responses_sse(translated)
            elif protocol == "anthropic-messages":
                for event_name, data in adapter.feed(event):
                    yield _anthropic_sse(event_name, data)
            else:
                for translated in adapter.feed(event):
                    yield f"data: {json.dumps(translated, separators=(',', ':'))}\n\n"

        if protocol == "openai-responses":
            for translated in adapter.finish(finish_reason):
                yield _responses_sse(translated)
        elif protocol == "anthropic-messages":
            for event_name, data in adapter.finish(finish_reason):
                yield _anthropic_sse(event_name, data)
        else:
            for translated in adapter.finish(finish_reason):
                yield f"data: {json.dumps(translated, separators=(',', ':'))}\n\n"
    finally:
        closer = getattr(source, "aclose", None)
        if callable(closer):
            with contextlib.suppress(Exception):
                await closer()


async def _openai_events(source: AsyncIterator[str]) -> AsyncIterator[dict[str, Any] | None]:
    buffer = ""
    async for chunk in source:
        buffer += chunk
        while "\n\n" in buffer:
            block, buffer = buffer.split("\n\n", 1)
            data_lines = [
                line[5:].strip()
                for line in block.splitlines()
                if line.startswith("data:")
            ]
            if not data_lines:
                continue
            raw = "\n".join(data_lines)
            if raw == "[DONE]":
                yield None
                continue
            try:
                event = json.loads(raw)
            except json.JSONDecodeError as error:
                raise GatewayUpstreamError(
                    502,
                    "upstream sent malformed SSE data",
                    failure_class="upstream_malformed",
                ) from error
            if not isinstance(event, dict):
                raise GatewayUpstreamError(
                    502,
                    "upstream sent a non-object SSE event",
                    failure_class="upstream_malformed",
                )
            yield event


def _responses_sse(event: dict[str, Any]) -> str:
    return (
        f"event: {event['type']}\n"
        f"data: {json.dumps(event, separators=(',', ':'))}\n\n"
    )


def _anthropic_sse(event_name: str, data: dict[str, Any]) -> str:
    return (
        f"event: {event_name}\n"
        f"data: {json.dumps(data, separators=(',', ':'))}\n\n"
    )


def _guardrail_marker_from_chunk(chunk: str) -> dict[str, Any] | None:
    if "__opentalos_guardrail_error__" not in chunk:
        return None
    for line in chunk.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            event = json.loads(line[5:].strip())
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and isinstance(event.get("__opentalos_guardrail_error__"), dict):
            return event["__opentalos_guardrail_error__"]
    return None


def _guardrail_error_for_protocol(protocol: str, info: dict[str, Any]) -> str:
    failure_class = str(info.get("class") or "guardrail_blocked")
    request_id = str(info.get("request_id") or "")
    guardrail = info.get("guardrail") if isinstance(info.get("guardrail"), dict) else {}
    unavailable = failure_class == "guardrail_unavailable"
    status = 503 if unavailable else 451
    code = "GUARDRAIL_UNAVAILABLE" if unavailable else "GUARDRAIL_BLOCKED"
    message = "guardrail unavailable" if unavailable else "response blocked by guardrail"
    if protocol == "openai-chat":
        body = {
            "error": {
                "class": failure_class, "request_id": request_id, "message": message,
                "guardrail": guardrail,
            }
        }
        return f"data: {json.dumps(body, ensure_ascii=False, separators=(',', ':'))}\n\ndata: [DONE]\n\n"
    if protocol == "openai-responses":
        body = {
            "type": "error", "code": failure_class, "message": message,
            "request_id": request_id, "guardrail": guardrail,
        }
        return f"event: error\ndata: {json.dumps(body, ensure_ascii=False, separators=(',', ':'))}\n\n"
    if protocol == "anthropic-messages":
        body = {
            "type": "error", "error": {"type": failure_class, "message": message},
            "request_id": request_id, "guardrail": guardrail,
        }
        return f"event: error\ndata: {json.dumps(body, ensure_ascii=False, separators=(',', ':'))}\n\n"
    body = {
        "error": {
            "code": status, "status": code, "message": message,
            "request_id": request_id, "guardrail": guardrail,
        }
    }
    return f"data: {json.dumps(body, ensure_ascii=False, separators=(',', ':'))}\n\n"
