import json
from pathlib import Path

import pytest

from gateway.request_log import GatewayRequestLog
from gateway.service import GatewayService
from gateway.upstream import GatewayStream
from gateway.usage import StreamUsageTracker
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def test_tracker_reads_openai_chat_usage() -> None:
    tracker = StreamUsageTracker()
    tracker.feed(_sse({"choices": [{"delta": {"content": "hi"}}]}))
    tracker.feed(
        _sse(
            {
                "choices": [],
                "usage": {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19},
            }
        )
    )
    tracker.finish()

    assert tracker.usage() == {
        "prompt_tokens": 12,
        "completion_tokens": 7,
        "total_tokens": 19,
        "cached_tokens": 0,
        "reasoning_tokens": 0,
    }


def test_tracker_reads_anthropic_usage() -> None:
    tracker = StreamUsageTracker()
    tracker.feed(
        _sse(
            {
                "type": "message_start",
                "message": {"usage": {"input_tokens": 20}},
            }
        )
    )
    tracker.feed(_sse({"type": "message_delta", "usage": {"output_tokens": 9}}))
    tracker.finish()

    assert tracker.usage() == {
        "prompt_tokens": 20,
        "completion_tokens": 9,
        "total_tokens": 29,
        "cached_tokens": 0,
        "reasoning_tokens": 0,
    }


def test_tracker_reads_responses_and_gemini_usage() -> None:
    responses = StreamUsageTracker()
    responses.feed(
        _sse(
            {
                "type": "response.completed",
                "response": {
                    "usage": {
                        "input_tokens": 30,
                        "output_tokens": 4,
                        "total_tokens": 34,
                    }
                },
            }
        )
    )
    responses.finish()
    assert responses.usage()["total_tokens"] == 34

    gemini = StreamUsageTracker()
    gemini.feed(
        _sse(
            {
                "usageMetadata": {
                    "promptTokenCount": 8,
                    "candidatesTokenCount": 3,
                    "totalTokenCount": 11,
                }
            }
        )
    )
    gemini.finish()
    assert gemini.usage()["total_tokens"] == 11


class _UsageUpstream:
    async def complete(self, resolved, payload):
        return {
            "id": "x",
            "object": "chat.completion",
            "model": payload.get("model"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        }

    async def stream(self, resolved, payload):
        async def body():
            yield _sse({"choices": [{"delta": {"content": "ok"}}]})
            yield _sse(
                {
                    "choices": [],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 6, "total_tokens": 17},
                }
            )
            yield "data: [DONE]\n\n"

        return GatewayStream(status_code=200, body=body())


@pytest.fixture
def gateway(tmp_path: Path):
    store = ControlPlaneStore(tmp_path / "gateway.db")
    account = store.create_account(
        provider="mock",
        name="Mock",
        backend="mock",
        api_key="local",
    )
    store.replace_models(
        account["id"],
        [ModelDescriptor("mock-model", "Mock", "mock", None, True, False, "manual")],
    )
    return GatewayService(store, upstreams={"mock": _UsageUpstream()})


async def test_streaming_request_records_usage_and_cost(gateway, monkeypatch) -> None:
    monkeypatch.setenv(
        "MODEL_PRICES",
        json.dumps({"mock-model": {"input": 1_000_000, "output": 2_000_000}}),
    )

    stream = await gateway.stream(
        {"model": "mock/mock-model", "messages": [{"role": "user", "content": "hi"}], "stream": True},
        client="127.0.0.1",
        client_name="codex",
        protocol="openai-chat",
    )
    chunks = [chunk async for chunk in stream.body]
    assert chunks

    entry = gateway.request_log.list(limit=1)[0]
    assert entry["input_tokens"] == 11
    assert entry["output_tokens"] == 6
    assert entry["total_tokens"] == 17
    assert entry["client_name"] == "codex"
    assert entry["cost_usd"] == 23.0  # 11 * 1 + 6 * 2 / 1_000_000 * 1_000_000


async def test_non_streaming_request_records_cost(gateway, monkeypatch) -> None:
    monkeypatch.setenv(
        "MODEL_PRICES",
        json.dumps({"mock-model": {"input": 1_000_000, "output": 2_000_000}}),
    )

    response = await gateway.complete(
        {"model": "mock/mock-model", "messages": [{"role": "user", "content": "hi"}]},
        client="127.0.0.1",
        client_name="opentalos-chat",
        protocol="openai-chat",
    )
    assert response["usage"]["total_tokens"] == 5

    entry = gateway.request_log.list(limit=1)[0]
    assert entry["cost_usd"] == 7.0  # 3 * 1 + 2 * 2


def test_tracker_reads_cache_and_reasoning_details() -> None:
    tracker = StreamUsageTracker()
    tracker.feed(
        _sse(
            {
                "usage": {
                    "prompt_tokens": 50,
                    "completion_tokens": 20,
                    "total_tokens": 70,
                    "prompt_tokens_details": {"cached_tokens": 30},
                    "completion_tokens_details": {"reasoning_tokens": 12},
                }
            }
        )
    )
    tracker.finish()
    usage = tracker.usage()
    assert usage["cached_tokens"] == 30
    assert usage["reasoning_tokens"] == 12


async def test_custom_model_price_overrides_environment_prices(gateway, monkeypatch) -> None:
    monkeypatch.setenv(
        "MODEL_PRICES",
        json.dumps({"mock-model": {"input": 9_000_000, "output": 9_000_000}}),
    )
    gateway.store.set_model_price(
        "mock-model",
        input_per_mtok=1_000_000,
        output_per_mtok=2_000_000,
    )
    gateway.store.set_price_currency("CNY")

    response = await gateway.complete(
        {"model": "mock/mock-model", "messages": [{"role": "user", "content": "hi"}]},
        client="127.0.0.1",
        client_name="opentalos-chat",
        protocol="openai-chat",
    )
    assert response["usage"]["total_tokens"] == 5
    entry = gateway.request_log.list(limit=1)[0]
    assert entry["cost_usd"] == 7.0
    assert entry["cost_currency"] == "CNY"
