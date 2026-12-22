"""Failure classification, cancellation, retry rules and request identity (016 US3 T022)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from apps.gateway.main import create_app
from gateway.errors import (
    FAILURE_CLASSES,
    GatewayError,
    classify_failure,
    scrub_error_text,
)
from gateway.service import GatewayService
from gateway.upstream import GatewayStream, GatewayUpstreamError
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


def _completion(resolved, content: str = "ok") -> dict:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1,
        "model": resolved.model_id,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def _setup(tmp_path: Path, names=("Primary", "Backup")) -> ControlPlaneStore:
    store = ControlPlaneStore(tmp_path / "gateway.db")
    for name in names:
        account = store.create_account(
            provider="openai",
            name=name,
            backend="openai-compatible",
            base_url=f"https://{name}.test/v1",
            api_key=f"{name}-key",
        )
        store.replace_models(
            account["id"],
            [ModelDescriptor("gpt-4o", "GPT-4o", "openai-chat", 128000, True, False, "provider")],
        )
    store.create_routing_group(
        name="pool",
        mode="order",
        members=[{"target": f"openai/{name}/gpt-4o"} for name in names],
    )
    return store


def test_failure_class_enum_and_scrubbing() -> None:
    assert {
        "client_cancelled", "upstream_timeout", "upstream_malformed",
        "invalid_request", "upstream_rejected", "no_eligible_candidate",
        "all_candidates_failed",
    } <= set(FAILURE_CLASSES)
    assert {
        "pricing_missing", "insufficient_balance", "tenant_suspended", "budget_exhausted",
    } <= set(FAILURE_CLASSES)
    assert classify_failure(GatewayUpstreamError(403, "no")) == "upstream_rejected"
    assert classify_failure(GatewayUpstreamError(504, "slow")) == "upstream_timeout"
    assert classify_failure(GatewayUpstreamError(502, "bad", failure_class="upstream_malformed")) == "upstream_malformed"
    assert classify_failure(asyncio.CancelledError()) == "client_cancelled"
    assert classify_failure(ValueError("bad input")) == "invalid_request"
    cleaned = scrub_error_text("failed https://user:secret@proxy.test token=abc123")
    assert "secret" not in cleaned and "abc123" not in cleaned
    assert "://***@" in cleaned


class StatusUpstream:
    def __init__(self, status: int | None = None) -> None:
        self.status = status
        self.calls = 0

    async def complete(self, resolved, payload):
        self.calls += 1
        if self.status is not None:
            raise GatewayUpstreamError(self.status, f"upstream {self.status} https://u:secret@x token=abc")
        return _completion(resolved)

    async def stream(self, resolved, payload):
        self.calls += 1
        if self.status is not None:
            raise GatewayUpstreamError(self.status, "stream rejected")

        async def body():
            yield 'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
            yield "data: [DONE]\n\n"

        return GatewayStream(status_code=200, body=body())


class MidStreamFailUpstream:
    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, resolved, payload):
        raise AssertionError("not used")

    async def stream(self, resolved, payload):
        self.calls += 1

        async def body():
            yield 'data: {"choices":[{"delta":{"content":"first"}}]}\n\n'
            raise GatewayUpstreamError(503, "broken mid-stream")

        return GatewayStream(status_code=200, body=body())


class BlockingUpstream:
    def __init__(self) -> None:
        self.started = asyncio.Event()

    async def complete(self, resolved, payload):
        self.started.set()
        await asyncio.Event().wait()

    async def stream(self, resolved, payload):
        self.started.set()
        await asyncio.Event().wait()


async def test_request_id_and_structured_error_response(tmp_path: Path) -> None:
    store = _setup(tmp_path, names=("Primary",))
    service = GatewayService(store, upstreams={"openai-compatible": StatusUpstream(403)})
    app = create_app(service)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/v1/chat/completions",
            headers={"X-Request-Id": "req-123", "X-OpenTalos-Client": "test"},
            json={"model": "openai/Primary/gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert response.status_code == 403
        assert response.headers["X-OpenTalos-Request-Id"] == "req-123"
        assert response.headers["X-Request-Id"] == "req-123"
        body = response.json()
        assert isinstance(body["detail"], str)
        assert body["error"]["class"] == "upstream_rejected"
        assert body["error"]["request_id"] == "req-123"
        assert "secret" not in response.text and "abc" not in response.text
        assert body["error"]["attempts"][0]["class"] == "upstream_rejected"
        logs = (await client.get("/v1/magpie/requests")).json()["requests"]
        assert logs[0]["id"] == "req-123"
        assert logs[0]["failure_class"] == "upstream_rejected"

        # generated request id when none supplied
        ok = await client.post(
            "/v1/chat/completions",
            json={"model": "openai/Primary/gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert ok.headers["X-OpenTalos-Request-Id"]


async def test_non_retryable_4xx_does_not_switch_candidate(tmp_path: Path) -> None:
    store = _setup(tmp_path)
    upstream = StatusUpstream(403)
    service = GatewayService(store, upstreams={"openai-compatible": upstream})
    with pytest.raises(GatewayError) as error:
        await service.complete(
            {"model": "group/pool", "messages": [{"role": "user", "content": "hi"}]},
            client="test",
        )
    assert error.value.failure_class == "upstream_rejected"
    assert upstream.calls == 1


async def test_retryable_error_switches_and_respects_max_attempts(tmp_path: Path) -> None:
    store = _setup(tmp_path, names=("A", "B", "C"))
    service = GatewayService(store, upstreams={"openai-compatible": StatusUpstream(429)})
    AppSettingsStore(store).update({"gateway_max_failover_attempts": 2})
    with pytest.raises(GatewayError) as error:
        await service.complete(
            {"model": "group/pool", "messages": [{"role": "user", "content": "hi"}]},
            client="test",
        )
    assert error.value.failure_class == "all_candidates_failed"
    assert len(error.value.attempts) == 2
    assert all(item["class"] for item in error.value.attempts)
    assert all("duration_ms" in item for item in error.value.attempts)
    assert error.value.status_code in (502, 504)


async def test_all_candidates_failed_aggregates_attempts(tmp_path: Path) -> None:
    store = _setup(tmp_path)
    service = GatewayService(store, upstreams={"openai-compatible": StatusUpstream(503)})
    with pytest.raises(GatewayError) as error:
        await service.complete(
            {"model": "group/pool", "messages": [{"role": "user", "content": "hi"}]},
            client="test",
        )
    assert error.value.failure_class == "all_candidates_failed"
    assert len(error.value.attempts) == 2
    assert {item["account_id"] for item in error.value.attempts}


async def test_stream_never_switches_after_first_event(tmp_path: Path) -> None:
    store = _setup(tmp_path)
    failing = MidStreamFailUpstream()
    backup = StatusUpstream()
    service = GatewayService(
        store,
        upstreams={"openai-compatible": failing},
    )
    # Patch upstream selection per account via wrapper
    class Router:
        def __init__(self):
            self.calls = {"A": 0, "B": 0}
        def __getitem__(self, backend):
            return self
        async def complete(self, resolved, payload):
            return await backup.complete(resolved, payload)
        async def stream(self, resolved, payload):
            if resolved.account_name == "Primary":
                self.calls["A"] += 1
                return await failing.stream(resolved, payload)
            self.calls["B"] += 1
            return await backup.stream(resolved, payload)

    router = Router()
    service._upstream = lambda backend: router
    stream = await service.stream(
        {"model": "group/pool", "messages": [{"role": "user", "content": "hi"}], "stream": True},
        client="test",
    )
    chunks = []
    with pytest.raises(GatewayUpstreamError):
        async for chunk in stream.body:
            chunks.append(chunk)
    assert chunks and "first" in chunks[0]
    assert router.calls["B"] == 0
    row = service.request_log.list(limit=1)[0]
    assert row["status"] == "error"
    assert row["failure_class"] in FAILURE_CLASSES


async def test_client_cancel_during_complete_is_client_cancelled(tmp_path: Path) -> None:
    store = _setup(tmp_path, names=("Primary",))
    upstream = BlockingUpstream()
    service = GatewayService(store, upstreams={"openai-compatible": upstream})
    task = asyncio.create_task(
        service.complete(
            {"model": "openai/Primary/gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
            client="test",
        )
    )
    await upstream.started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    row = service.request_log.list(limit=1)[0]
    assert row["failure_class"] == "client_cancelled"
    assert row["billable"] == 0


async def test_client_cancel_during_stream_marks_cancelled(tmp_path: Path) -> None:
    store = _setup(tmp_path, names=("Primary",))
    service = GatewayService(store, upstreams={"openai-compatible": StatusUpstream()})
    stream = await service.stream(
        {"model": "openai/Primary/gpt-4o", "messages": [{"role": "user", "content": "hi"}], "stream": True},
        client="test",
    )
    iterator = stream.body.__aiter__()
    await iterator.__anext__()
    await iterator.aclose()
    row = service.request_log.list(limit=1)[0]
    assert row["failure_class"] == "client_cancelled"
    assert row["billable"] == 0
