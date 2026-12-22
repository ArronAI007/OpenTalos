"""Tool call fidelity and reasoning translation (016 US2 T018)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from apps.gateway.main import create_app
from gateway.inbound_anthropic import (
    AnthropicInboundStreamAdapter,
    anthropic_request_to_chat,
    chat_response_to_anthropic,
)
from gateway.inbound_gemini import (
    chat_request_to_gemini,
    gemini_response_to_chat,
)
from gateway.inbound_responses import ResponsesStreamAdapter
from gateway.service import GatewayService
from gateway.upstream import GatewayStream
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


def _chunk(delta: dict) -> dict:
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": None}]}


def test_parallel_tool_calls_keep_ids_and_aggregate_arguments() -> None:
    chunks = [
        _chunk({"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "lookup", "arguments": '{"q":'}}]}),
        _chunk({"tool_calls": [{"index": 0, "function": {"arguments": '"a"}'}}]}),
        _chunk({"tool_calls": [{"index": 1, "id": "call_2", "function": {"name": "fetch", "arguments": '{"u":"x"}'}}]}),
    ]
    adapter = ResponsesStreamAdapter("m")
    for chunk in chunks:
        adapter.feed(chunk)
    events = adapter.finish("tool_calls")
    completed = next(e for e in events if e["type"] == "response.completed")
    calls = [item for item in completed["response"]["output"] if item["type"] == "function_call"]
    assert {c["call_id"] for c in calls} == {"call_1", "call_2"}
    by_id = {c["call_id"]: c for c in calls}
    assert json.loads(by_id["call_1"]["arguments"]) == {"q": "a"}
    assert json.loads(by_id["call_2"]["arguments"]) == {"u": "x"}


def test_anthropic_stream_adapter_emits_distinct_tool_blocks() -> None:
    adapter = AnthropicInboundStreamAdapter("claude")
    chunks = [
        _chunk({"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "lookup", "arguments": '{"q":'}}]}),
        _chunk({"tool_calls": [{"index": 0, "function": {"arguments": '"a"}'}}]}),
        _chunk({"tool_calls": [{"index": 1, "id": "call_2", "function": {"name": "fetch", "arguments": '{"u":"x"}'}}]}),
    ]
    events = []
    for chunk in chunks:
        events.extend(adapter.feed(chunk))
    events.extend(adapter.finish("tool_calls"))
    starts = [
        data for name, data in events
        if name == "content_block_start" and data["content_block"]["type"] == "tool_use"
    ]
    assert {block["content_block"]["id"] for block in starts} == {"call_1", "call_2"}
    assert {block["content_block"]["name"] for block in starts} == {"lookup", "fetch"}
    deltas = [
        data for name, data in events if name == "content_block_delta"
    ]
    by_index: dict[int, str] = {}
    for delta in deltas:
        if delta["delta"]["type"] == "input_json_delta":
            by_index[delta["index"]] = by_index.get(delta["index"], "") + delta["delta"]["partial_json"]
    assert sorted(by_index.values()) == ['{"q":"a"}', '{"u":"x"}']


def test_reasoning_is_separate_and_tool_errors_preserved() -> None:
    anthropic = chat_response_to_anthropic(
        {
            "choices": [{"message": {
                "role": "assistant",
                "content": "answer",
                "reasoning_content": "thinking",
                "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": "{\"q\":\"a\"}"}}],
            }, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 2, "completion_tokens": 3},
        },
        "claude",
    )
    blocks = anthropic["content"]
    assert any(b["type"] == "thinking" and b["thinking"] == "thinking" for b in blocks)
    assert any(b["type"] == "text" and b["text"] == "answer" for b in blocks)
    assert any(b["type"] == "tool_use" and b["id"] == "call_1" for b in blocks)

    canonical = anthropic_request_to_chat(
        {
            "model": "claude",
            "max_tokens": 64,
            "messages": [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": [
                    {"type": "thinking", "thinking": "hmm"},
                    {"type": "text", "text": "calling"},
                    {"type": "tool_use", "id": "call_1", "name": "lookup", "input": {"q": "a"}},
                ]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "call_1", "content": "failed", "is_error": True}
                ]},
            ],
        }
    )
    assistant = next(m for m in canonical["messages"] if m["role"] == "assistant")
    assert assistant["reasoning_content"] == "hmm"
    assert assistant["content"] == "calling"
    tool_msg = next(m for m in canonical["messages"] if m["role"] == "tool")
    assert tool_msg["is_error"] is True


def test_gemini_tool_result_and_thought_translation() -> None:
    translated = chat_request_to_gemini(
        {
            "model": "gemini",
            "messages": [
                {"role": "assistant", "content": None, "reasoning_content": "plan", "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": "{\"q\":\"a\"}"}}
                ]},
                {"role": "tool", "tool_call_id": "call_1", "name": "lookup", "content": "boom", "is_error": True},
            ],
        }
    )
    model_parts = translated["contents"][0]["parts"]
    assert any(p.get("thought") for p in model_parts)
    function_response = translated["contents"][1]["parts"][0]["functionResponse"]
    assert function_response["name"] == "lookup"
    assert function_response["response"]["error"] is True

    canonical = gemini_response_to_chat(
        {"candidates": [{"content": {"parts": [
            {"text": "thinking", "thought": True},
            {"text": "answer"},
        ]}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 2}},
        "gemini",
    )
    message = canonical["choices"][0]["message"]
    assert message["reasoning_content"] == "thinking"
    assert message["content"] == "answer"


class ReasoningUpstream:
    async def complete(self, resolved, payload):
        return {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 1,
            "model": payload["model"],
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }

    async def stream(self, resolved, payload):
        async def body():
            yield 'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
            yield "data: [DONE]\n\n"

        return GatewayStream(status_code=200, body=body())


async def test_reasoning_suppression_warning_header(tmp_path: Path) -> None:
    store = ControlPlaneStore(tmp_path / "gateway.db")
    account = store.create_account(
        provider="openai", name="Primary", backend="openai-compatible",
        base_url="https://example.test/v1", api_key="secret",
    )
    store.replace_models(
        account["id"],
        [ModelDescriptor("gpt-4o", "GPT-4o", "openai-chat", 128000, True, False, "provider")],
    )
    service = GatewayService(store, upstreams={"openai-compatible": ReasoningUpstream()})
    app = create_app(service)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/v1/chat/completions",
            json={
                "model": "openai/gpt-4o",
                "messages": [{"role": "user", "content": "hi"}],
                "reasoning_effort": "high",
            },
        )
        assert response.status_code == 200
        assert "reasoning_suppressed" in response.headers["X-OpenTalos-Warnings"]
        logs = (await client.get("/v1/magpie/requests")).json()["requests"]
        assert "reasoning_suppressed" in logs[0]["warnings"]
        assert logs[0]["failure_class"] is None
