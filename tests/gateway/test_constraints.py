"""Constraint filtering, preferences, and candidate health cooldown (016 US4)."""

from __future__ import annotations

import datetime
import json
from pathlib import Path

import pytest

from gateway.errors import GatewayError
from gateway.routing import RoutingEngine, RoutingError
from gateway.service import GatewayService
from gateway.upstream import GatewayStream, GatewayUpstreamError
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


def _completion(resolved, content="ok"):
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1,
        "model": resolved.model_id,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


class RecordingUpstream:
    def __init__(self, fail_accounts: set[str] | None = None):
        self.calls: list[str] = []
        self.fail_accounts = fail_accounts or set()

    async def complete(self, resolved, payload):
        self.calls.append(resolved.account_name)
        if resolved.account_name in self.fail_accounts:
            raise GatewayUpstreamError(429, "rate limited")
        return _completion(resolved, resolved.account_name)

    async def stream(self, resolved, payload):
        self.calls.append(resolved.account_name)
        async def body():
            yield 'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
            yield "data: [DONE]\n\n"
        return GatewayStream(status_code=200, body=body())


def _store_with_models(tmp_path: Path) -> ControlPlaneStore:
    store = ControlPlaneStore(tmp_path / "gateway.db")
    specs = [
        ("A", "small", 200, False, False, False),
        ("B", "big", 100000, True, False, False),
    ]
    for account_name, model_id, context, tools, thinking, vision in specs:
        account = store.create_account(
            provider="openai",
            name=account_name,
            backend="openai-compatible",
            base_url=f"https://{account_name}.test/v1",
            api_key="key",
        )
        store.replace_models(
            account["id"],
            [ModelDescriptor(model_id, model_id, "openai-chat", context, tools, thinking, "provider")],
        )
    return store


async def test_tool_requirement_excludes_non_tool_candidate(tmp_path: Path) -> None:
    store = _store_with_models(tmp_path)
    store.create_routing_group(
        name="pool", mode="order",
        members=[{"target": "openai/A/small"}, {"target": "openai/B/big"}],
    )
    upstream = RecordingUpstream()
    service = GatewayService(store, upstreams={"openai-compatible": upstream})
    response = await service.complete(
        {
            "model": "group/pool",
            "messages": [{"role": "user", "content": "hi"}],
            "tools": [{"type": "function", "function": {"name": "t", "parameters": {}}}],
        },
        client="test",
    )
    assert upstream.calls == ["B"]
    assert response["choices"][0]["message"]["content"] == "B"
    row = service.request_log.list(limit=1)[0]
    assert "missing_capability" in json.dumps(row["routing_trace"], ensure_ascii=False)


async def test_context_too_long_returns_no_eligible_candidate_with_reasons(tmp_path: Path) -> None:
    store = _store_with_models(tmp_path)
    store.create_routing_group(name="tiny", mode="order", members=[{"target": "openai/A/small"}])
    service = GatewayService(store, upstreams={"openai-compatible": RecordingUpstream()})
    with pytest.raises(GatewayError) as error:
        await service.complete(
            {"model": "group/tiny", "messages": [{"role": "user", "content": "x" * 2000}]},
            client="test",
        )
    assert error.value.failure_class == "no_eligible_candidate"
    assert error.value.status_code == 400
    assert "context_too_long" in error.value.detail
    row = service.request_log.list(limit=1)[0]
    assert row["failure_class"] == "no_eligible_candidate"
    excluded = json.loads(row["excluded"])
    assert excluded[0]["reason"] == "context_too_long"


async def test_preference_cheapest_and_free_reorder_candidates(tmp_path: Path) -> None:
    store = _store_with_models(tmp_path)
    store.set_model_price("small", input_per_mtok=10, output_per_mtok=10)
    store.set_model_price("big", input_per_mtok=1, output_per_mtok=1)
    store.create_routing_group(
        name="cheap", mode="order", preference="cheapest",
        members=[{"target": "openai/A/small"}, {"target": "openai/B/big"}],
    )
    upstream = RecordingUpstream()
    service = GatewayService(store, upstreams={"openai-compatible": upstream})
    await service.complete(
        {"model": "group/cheap", "messages": [{"role": "user", "content": "hi"}]},
        client="test",
    )
    assert upstream.calls == ["B"]
    row = service.request_log.list(limit=1)[0]
    trace = row["routing_trace"]
    assert trace["preference"]["mode"] == "cheapest"

    store.set_model_price("small", input_per_mtok=0, output_per_mtok=0)
    group = store.get_routing_group("cheap")
    store.update_routing_group(group["id"], preference="free")
    upstream.calls.clear()
    await service.complete(
        {"model": "group/cheap", "messages": [{"role": "user", "content": "hi"}]},
        client="test",
    )
    assert upstream.calls == ["A"]


def test_budget_constraint_excludes_expensive_candidate(tmp_path: Path) -> None:
    store = _store_with_models(tmp_path)
    store.set_model_price("small", input_per_mtok=50, output_per_mtok=50)
    store.set_model_price("big", input_per_mtok=1, output_per_mtok=1)
    store.create_routing_group(
        name="budget", mode="order",
        members=[{"target": "openai/A/small"}, {"target": "openai/B/big"}],
    )
    engine = RoutingEngine(store)
    decision = engine.decide("group/budget", requirements={"max_cost_usd": 5})
    assert [c.model_id for c in decision.candidates] == ["big"]
    assert decision.trace["excluded"][0]["reason"] == "budget_exhausted"


async def test_disabled_model_has_no_candidate(tmp_path: Path) -> None:
    store = _store_with_models(tmp_path)
    AppSettingsStore(store).update({"disabled_models": "small"})
    store.create_routing_group(name="tiny", mode="order", members=[{"target": "openai/A/small"}])
    engine = RoutingEngine(store)
    with pytest.raises(RoutingError):
        engine.decide("group/tiny")


async def test_candidate_cooldown_after_threshold_and_recovery(tmp_path: Path) -> None:
    store = _store_with_models(tmp_path)
    store.create_routing_group(
        name="pool", mode="order",
        members=[{"target": "openai/A/small"}, {"target": "openai/B/big"}],
    )
    upstream = RecordingUpstream(fail_accounts={"A"})
    service = GatewayService(store, upstreams={"openai-compatible": upstream})
    for _ in range(3):
        await service.complete(
            {"model": "group/pool", "messages": [{"role": "user", "content": "hi"}]},
            client="test",
        )
    # After 3 consecutive failures A is cooling down.
    assert upstream.calls.count("A") == 3
    account_id = next(a for a in store.list_accounts() if a["name"] == "A")["id"]
    health = service.request_log.get_candidate_health(account_id, "small")
    assert health["in_cooldown"] is True
    await service.complete(
        {"model": "group/pool", "messages": [{"role": "user", "content": "hi"}]},
        client="test",
    )
    assert upstream.calls.count("A") == 3
    row = service.request_log.list(limit=1)[0]
    trace = row["routing_trace"]
    assert any(item["reason"] == "cooldown" for item in trace["excluded"])

    # Simulate cooldown expiry: record failure with an old timestamp so cooldown is in the past.
    past = datetime.datetime.now(datetime.UTC) - datetime.timedelta(minutes=5)
    service.request_log.record_candidate_failure(
        account_id, "small", threshold=3, cooldown_seconds=60, now=past
    )
    await service.complete(
        {"model": "group/pool", "messages": [{"role": "user", "content": "hi"}]},
        client="test",
    )
    assert upstream.calls.count("A") == 4


async def test_candidate_success_resets_failure_count(tmp_path: Path) -> None:
    store = _store_with_models(tmp_path)
    service = GatewayService(store, upstreams={"openai-compatible": RecordingUpstream()})
    account_id = store.list_accounts()[0]["id"]
    service.request_log.record_candidate_failure(account_id, "small", threshold=3, cooldown_seconds=60)
    assert service.request_log.get_candidate_health(account_id, "small")["consecutive_failures"] == 1
    service.request_log.record_candidate_success(account_id, "small")
    assert service.request_log.get_candidate_health(account_id, "small")["consecutive_failures"] == 0
