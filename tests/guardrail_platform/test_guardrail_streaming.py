"""Internal streaming sliding window tests (020 US3 T020)."""

from __future__ import annotations

import json

from guardrail_platform.streaming import GuardrailStreamState, guardrail_stream


def _sse(delta, finish=None):
    return f"data: {json.dumps({'id': 'x', 'object': 'chat.completion.chunk', 'created': 1, 'model': 'm', 'choices': [{'index': 0, 'delta': delta, 'finish_reason': finish}]})}\n\n"


async def _source(chunks):
    for chunk in chunks:
        yield chunk


def _texts(outputs):
    texts = []
    for chunk in outputs:
        for line in chunk.splitlines():
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                continue
            event = json.loads(raw)
            if "__opentalos_guardrail_error__" in event:
                continue
            for choice in event.get("choices") or []:
                delta = choice.get("delta") or {}
                if isinstance(delta.get("content"), str):
                    texts.append(delta["content"])
    return "".join(texts)


async def test_stream_redacts_cross_chunk_with_window_and_finalizes() -> None:
    seen_lengths: list[int] = []
    finalized: list[GuardrailStreamState] = []

    async def evaluate(text: str):
        seen_lengths.append(len(text))
        if "SECRET" in text:
            return {"decision": "redact", "redacted_text": text.replace("SECRET", "[REDACTED:credentials]"),
                    "hits": [{"policy_id": "p", "rule_id": "r", "category": "credentials",
                              "action": "redact", "match_type": "builtin", "source": "local",
                              "match_count": 1}], "warnings": []}
        return {"decision": "allow", "redacted_text": text, "hits": [], "warnings": []}

    chunks = [
        _sse({"content": "a" * 80}),
        _sse({"content": "SEC"}),
        _sse({"content": "RET"}),
        _sse({"content": "b" * 80}),
        'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n',
        "data: [DONE]\n\n",
    ]
    state = GuardrailStreamState()
    outputs = []
    async for chunk in guardrail_stream(
        _source(chunks), evaluate=evaluate, window_chars=64, state=state,
        request_id="req-s1", on_finalize=finalized.append,
    ):
        outputs.append(chunk)
    text = _texts(outputs)
    assert "SECRET" not in text and "[REDACTED:credentials]" in text
    assert "a" * 80 in text and "b" * 80 in text
    assert outputs[-1] == "data: [DONE]\n\n"
    assert seen_lengths and max(seen_lengths) <= 128
    assert state.delivered_any is True and state.blocked is False
    assert len(finalized) == 1 and finalized[0] is state
    assert state.hits and state.hits[0]["category"] == "credentials"


async def test_stream_block_emits_marker_and_stops_without_content() -> None:
    finalized = []

    async def evaluate(text: str):
        if "hate speech" in text:
            return {"decision": "block", "redacted_text": "[REDACTED:hate]",
                    "hits": [{"policy_id": "p", "rule_id": "r", "category": "hate",
                              "action": "block", "match_type": "builtin", "source": "local",
                              "match_count": 1}], "warnings": []}
        return {"decision": "allow", "redacted_text": text, "hits": [], "warnings": []}

    chunks = [_sse({"content": "hello "}), _sse({"content": "hate "}), _sse({"content": "speech"}), "data: [DONE]\n\n"]
    state = GuardrailStreamState()
    outputs = []
    async for chunk in guardrail_stream(
        _source(chunks), evaluate=evaluate, window_chars=64, state=state,
        request_id="req-s2", on_finalize=finalized.append,
    ):
        outputs.append(chunk)
    assert state.blocked is True and state.action == "block"
    assert state.delivered_any is False and state.delivered_output_chars == 0
    assert any("__opentalos_guardrail_error__" in item for item in outputs)
    assert "hate speech" not in "".join(outputs)
    assert "hello " not in "".join(outputs)
    # no normal finish/DONE after block marker
    assert not any("[DONE]" in item for item in outputs)
    assert len(finalized) == 1


async def test_stream_tool_call_arguments_are_checked_and_warn_recorded() -> None:
    async def evaluate(text: str):
        if "SECRETTOKEN" in text:
            return {"decision": "redact", "redacted_text": text.replace("SECRETTOKEN", "[REDACTED:credentials]"),
                    "hits": [{"policy_id": "p", "rule_id": "r", "category": "credentials",
                              "action": "redact", "match_type": "builtin", "source": "local",
                              "match_count": 1}], "warnings": []}
        if "badword" in text:
            return {"decision": "warn", "redacted_text": text,
                    "hits": [{"policy_id": "p", "rule_id": "w", "category": "custom",
                              "action": "warn", "match_type": "keyword", "source": "local",
                              "match_count": 1}],
                    "warnings": [{"policy_id": "p", "rule_id": "w", "category": "custom", "action": "warn"}]}
        return {"decision": "allow", "redacted_text": text, "hits": [], "warnings": []}

    tool_chunks = [
        _sse({"tool_calls": [{"index": 0, "id": "call-1", "type": "function",
                              "function": {"name": "query", "arguments": '{"token":"SEC'}}]}),
        _sse({"tool_calls": [{"index": 0, "function": {"arguments": 'RETTOKEN"}'}}]}),
        _sse({"content": "badword"}),
        'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n',
        "data: [DONE]\n\n",
    ]
    state = GuardrailStreamState()
    outputs = []
    async for chunk in guardrail_stream(
        _source(tool_chunks), evaluate=evaluate, window_chars=64, state=state,
        request_id="req-s3",
    ):
        outputs.append(chunk)
    combined = "".join(outputs)
    assert "SECRETTOKEN" not in combined and "[REDACTED:credentials]" in combined
    assert state.warnings and state.warnings[0]["category"] == "custom"
    assert "tool_calls" in combined and '"name":"query"' in combined
