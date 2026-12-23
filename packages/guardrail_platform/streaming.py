"""Canonical Chat SSE incremental guardrail streaming with bounded sliding window (020 US3)."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

TEXT_FIELDS = ("content", "reasoning_content", "reasoning", "refusal")


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _sse_error_marker(info: dict[str, Any]) -> str:
    return _sse({"__opentalos_guardrail_error__": info})


def _extract_text(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "".join(parts) if parts else None
    return None


def _merge_hits(existing: list[dict[str, Any]], new_hits: list[dict[str, Any]]) -> None:
    for hit in new_hits or []:
        existing.append(dict(hit))


class GuardrailStreamState:
    def __init__(self) -> None:
        self.blocked = False
        self.unavailable = False
        self.action = "allow"
        self.policy_id: str | None = None
        self.rule_id: str | None = None
        self.category: str | None = None
        self.reason: str | None = None
        self.delivered_output_chars = 0
        self.delivered_any = False
        self.hits: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []
        self.exhausted = False

    def as_context(self) -> dict[str, Any]:
        return {
            "blocked": self.blocked,
            "unavailable": self.unavailable,
            "action": self.action,
            "policy_id": self.policy_id,
            "rule_id": self.rule_id,
            "category": self.category,
            "reason": self.reason,
            "delivered_output_chars": self.delivered_output_chars,
            "delivered_any": self.delivered_any,
            "hits": self.hits,
            "warnings": self.warnings,
        }


async def guardrail_stream(
    source: AsyncIterator[str],
    *,
    evaluate: Callable[[str], Awaitable[dict[str, Any]]],
    window_chars: int,
    state: GuardrailStreamState,
    request_id: str,
    on_finalize: Callable[[GuardrailStreamState], None] | None = None,
) -> AsyncIterator[str]:
    window = max(64, int(window_chars))
    base_meta: dict[str, Any] = {
        "id": "chatcmpl-stream", "object": "chat.completion.chunk",
        "created": 0, "model": "",
    }
    finish_reason: str | None = None
    usage: dict[str, Any] | None = None
    buffers: dict[str, str] = {field: "" for field in TEXT_FIELDS}
    tool_calls: dict[int, dict[str, Any]] = {}

    def _meta() -> dict[str, Any]:
        return dict(base_meta)

    def _delta_event(field: str, text: str) -> str:
        return _sse({
            "id": base_meta["id"], "object": base_meta["object"],
            "created": base_meta["created"], "model": base_meta["model"],
            "choices": [{"index": 0, "delta": {field: text}, "finish_reason": None}],
        })

    def _record_result(result: dict[str, Any]) -> None:
        _merge_hits(state.hits, result.get("hits") or [])
        state.warnings.extend(result.get("warnings") or [])

    def _mark_error(result: dict[str, Any], info: dict[str, Any]) -> str:
        if result.get("decision") == "unavailable":
            state.unavailable = True
            state.action = "block"
            state.reason = result.get("reason") or (info.get("guardrail") or {}).get("reason") or "provider_unavailable"
            info["class"] = "guardrail_unavailable"
            info.setdefault("guardrail", {}).setdefault("reason", state.reason)
        else:
            state.blocked = True
            state.action = "block"
            state.policy_id = info.get("policy_id")
            state.rule_id = info.get("rule_id")
            state.category = info.get("category")
        return _sse_error_marker(info)

    def _error_info(result: dict[str, Any]) -> dict[str, Any]:
        hits = [h for h in (result.get("hits") or []) if h.get("action") == "block"]
        first = hits[0] if hits else {}
        return {
            "class": "guardrail_blocked", "request_id": request_id,
            "guardrail": {
                "stage": "response", "policy_id": first.get("policy_id"),
                "rule_id": first.get("rule_id"), "category": first.get("category"),
                "action": "block",
            },
        }

    async def _process_field(field: str, *, final: bool) -> list[str]:
        outputs: list[str] = []
        buffer = buffers[field]
        if not buffer:
            return outputs
        # Process in chunks so buffer stays <= 2*window.
        while buffer and (final or len(buffer) > window):
            result = await evaluate(buffer)
            _record_result(result)
            decision = result.get("decision", "allow")
            if decision in {"block", "unavailable"}:
                result_info = _error_info(result)
                outputs.append(_mark_error(result, result_info))
                buffers[field] = ""
                return outputs
            redacted = str(result.get("redacted_text") if result.get("redacted_text") is not None else buffer)
            if final:
                prefix, tail = redacted, ""
            else:
                emit_len = max(0, len(redacted) - window)
                prefix, tail = redacted[:emit_len], redacted[emit_len:]
                if emit_len == 0:
                    # avoid infinite loop when redaction shortened text
                    if len(buffer) <= window:
                        buffers[field] = buffer
                        break
                    emit_len = max(1, len(buffer) - window)
                    prefix, tail = redacted[:emit_len], redacted[emit_len:]
            buffers[field] = tail
            if prefix:
                outputs.append(_delta_event(field, prefix))
                state.delivered_output_chars += len(prefix)
                state.delivered_any = True
            if final:
                break
            # If redaction made buffer shrink under window, wait for more input.
            if len(buffers[field]) <= window:
                break
            buffer = buffers[field]
        return outputs

    try:
        raw_buffer = ""
        async for chunk in source:
            raw_buffer += chunk
            while "\n\n" in raw_buffer:
                block, raw_buffer = raw_buffer.split("\n\n", 1)
                data_lines = [
                    line[5:].strip() for line in block.splitlines() if line.startswith("data:")
                ]
                if not data_lines:
                    continue
                raw = "\n".join(data_lines)
                if raw == "[DONE]":
                    continue
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict):
                    continue
                for key in ("id", "object", "created", "model"):
                    if event.get(key) is not None and not base_meta["model"] or key in {"id", "created", "model"} and event.get(key) is not None:
                        base_meta[key] = event[key]
                if isinstance(event.get("usage"), dict):
                    usage = event["usage"]
                choices = event.get("choices") or []
                for choice in choices:
                    if not isinstance(choice, dict):
                        continue
                    delta = choice.get("delta") or {}
                    if choice.get("finish_reason"):
                        finish_reason = choice["finish_reason"]
                    for field in TEXT_FIELDS:
                        text = _extract_text(delta.get(field))
                        while text:
                            piece, text = text[:window], text[window:]
                            buffers[field] += piece
                            if len(buffers[field]) > window:
                                for output in await _process_field(field, final=False):
                                    yield output
                                if state.blocked or state.unavailable:
                                    return
                    for call in delta.get("tool_calls") or []:
                        if not isinstance(call, dict):
                            continue
                        index = int(call.get("index") or 0)
                        entry = tool_calls.setdefault(index, {
                            "id": call.get("id") or f"call_{index}",
                            "type": call.get("type") or "function",
                            "function": {"name": "", "arguments": ""},
                        })
                        if call.get("id"):
                            entry["id"] = call["id"]
                        function = call.get("function") or {}
                        if isinstance(function, dict):
                            if function.get("name"):
                                entry["function"]["name"] += str(function["name"])
                            if function.get("arguments"):
                                entry["function"]["arguments"] += str(function["arguments"])
        # Final flush text fields
        for field in TEXT_FIELDS:
            if buffers[field]:
                for output in await _process_field(field, final=True):
                    yield output
                if state.blocked or state.unavailable:
                    return
        # Evaluate completed tool call arguments
        for index in sorted(tool_calls):
            entry = tool_calls[index]
            arguments = entry["function"]["arguments"]
            if arguments:
                result = await evaluate(arguments)
                _record_result(result)
                if result.get("decision") in {"block", "unavailable"}:
                    yield _mark_error(result, _error_info(result))
                    return
                entry["function"]["arguments"] = str(
                    result.get("redacted_text") if result.get("redacted_text") is not None else arguments
                )
            yield _sse({
                "id": base_meta["id"], "object": base_meta["object"],
                "created": base_meta["created"], "model": base_meta["model"],
                "choices": [{
                    "index": 0,
                    "delta": {"tool_calls": [{"index": index, **entry}]},
                    "finish_reason": None,
                }],
            })
        finish_event: dict[str, Any] = {
            "id": base_meta["id"], "object": base_meta["object"],
            "created": base_meta["created"], "model": base_meta["model"],
            "choices": [{"index": 0, "delta": {}, "finish_reason": finish_reason or "stop"}],
        }
        if usage is not None:
            finish_event["usage"] = usage
        yield _sse(finish_event)
        yield "data: [DONE]\n\n"
    finally:
        state.exhausted = True
        if on_finalize is not None:
            with contextlib.suppress(Exception):
                on_finalize(state)
        closer = getattr(source, "aclose", None)
        if callable(closer):
            with contextlib.suppress(Exception):
                await closer()
