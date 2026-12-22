"""Streaming incrementality and malformed-upstream classification (016 US1 T013)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from gateway.errors import GatewayError, classify_failure
from gateway.service import GatewayService
from gateway.streaming import _openai_events
from gateway.upstream import GatewayStream, GatewayUpstreamError
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


async def _source(chunks):
    for chunk in chunks:
        yield chunk


async def test_malformed_sse_is_classified_upstream_malformed() -> None:
    with pytest.raises(GatewayUpstreamError) as error:
        async for _ in _openai_events(_source(["data: {not json}\n\n"])):
            pass
    assert error.value.failure_class == "upstream_malformed"
    assert classify_failure(error.value) == "upstream_malformed"


async def test_non_object_sse_event_is_malformed() -> None:
    with pytest.raises(GatewayUpstreamError) as error:
        async for _ in _openai_events(_source(["data: [1,2]\n\n"])):
            pass
    assert error.value.failure_class == "upstream_malformed"


class SlowFirstChunkUpstream:
    """Yields the first chunk immediately, then blocks on an event."""

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.consumed_all = False

    async def complete(self, resolved, payload):
        raise AssertionError("not used")

    async def stream(self, resolved, payload):
        release = self.release

        async def body():
            yield 'data: {"choices":[{"delta":{"content":"first"}}]}\n\n'
            await release.wait()
            self.consumed_all = True
            yield 'data: {"choices":[{"delta":{"content":"second"}}]}\n\n'
            yield "data: [DONE]\n\n"

        return GatewayStream(status_code=200, body=body())


class EmptyStreamUpstream:
    async def complete(self, resolved, payload):
        raise AssertionError("not used")

    async def stream(self, resolved, payload):
        async def body():
            if False:
                yield ""

        return GatewayStream(status_code=200, body=body())


def _store(tmp_path: Path) -> ControlPlaneStore:
    store = ControlPlaneStore(tmp_path / "gateway.db")
    account = store.create_account(
        provider="openai",
        name="Primary",
        backend="openai-compatible",
        base_url="https://example.test/v1",
        api_key="secret",
    )
    store.replace_models(
        account["id"],
        [ModelDescriptor("gpt-4o", "GPT-4o", "openai-chat", 128000, True, False, "provider")],
    )
    return store


async def test_stream_returns_before_upstream_finishes(tmp_path: Path) -> None:
    upstream = SlowFirstChunkUpstream()
    service = GatewayService(_store(tmp_path), upstreams={"openai-compatible": upstream})
    stream = await asyncio.wait_for(
        service.stream(
            {"model": "openai/gpt-4o", "messages": [{"role": "user", "content": "hi"}], "stream": True},
            client="test",
        ),
        timeout=1.0,
    )
    iterator = stream.body.__aiter__()
    first = await asyncio.wait_for(iterator.__anext__(), timeout=0.5)
    assert "first" in first
    assert upstream.consumed_all is False
    upstream.release.set()
    rest = [chunk async for chunk in iterator]
    assert any("second" in chunk for chunk in rest)


async def test_stream_with_no_events_is_upstream_malformed(tmp_path: Path) -> None:
    service = GatewayService(_store(tmp_path), upstreams={"openai-compatible": EmptyStreamUpstream()})
    with pytest.raises(GatewayError) as error:
        await service.stream(
            {"model": "openai/gpt-4o", "messages": [{"role": "user", "content": "hi"}], "stream": True},
            client="test",
        )
    assert error.value.failure_class == "all_candidates_failed"
    assert error.value.attempts and error.value.attempts[0]["class"] == "upstream_malformed"
