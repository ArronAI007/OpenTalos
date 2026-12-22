"""Gateway governance integration: entitlements, quotas, rate limits, wallet and streams (019 US3)."""

from __future__ import annotations

import httpx
import pytest
from billing_platform.service import BillingService
from gateway.service import GatewayService
from gateway.upstream import GatewayStream, GatewayUpstreamError
from gateway_access.store import GatewayAccessStore
from governance_platform.service import GovernanceService
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor

from apps.gateway.main import create_app

MODEL = "openai/Primary/gpt-4o"


def _completion(payload, content="ok"):
    return {
        "id": "chatcmpl-gov", "object": "chat.completion", "created": 1,
        "model": payload.get("model"),
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 100, "total_tokens": 200},
    }


class FakeUpstream:
    def __init__(self):
        self.calls = 0

    async def complete(self, resolved, payload):
        self.calls += 1
        return _completion(payload)

    async def stream(self, resolved, payload):
        self.calls += 1

        async def body():
            yield 'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
            yield 'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":100,"completion_tokens":200}}\n\n'
            yield "data: [DONE]\n\n"

        return GatewayStream(status_code=200, body=body())


class FailingStreamUpstream(FakeUpstream):
    async def stream(self, resolved, payload):
        self.calls += 1

        async def body():
            yield 'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
            raise GatewayUpstreamError(503, "stream broken", failure_class="all_candidates_failed")

        return GatewayStream(status_code=200, body=body())


@pytest.fixture
async def gov_gateway(tmp_path, monkeypatch):
    async def build(plan_overrides=None, *, fund=10_000_000, assign=True, upstream=None):
        db = tmp_path / f"gw-{len(str(plan_overrides))}-{fund}.db"
        monkeypatch.setenv("OPENTALOS_DB_PATH", str(db))
        monkeypatch.delenv("OPENTALOS_BILLING_ENABLED", raising=False)
        store = ControlPlaneStore(db)
        account = store.create_account(
            provider="openai", name="Primary", backend="openai-compatible",
            base_url="https://example.test/v1", api_key="secret",
        )
        store.replace_models(
            account["id"],
            [ModelDescriptor("gpt-4o", "GPT-4o", "openai-chat", 128000, True, False, "provider")],
        )
        billing = BillingService(db, control_store=store)
        access = GatewayAccessStore(db)
        upstream = upstream or FakeUpstream()
        governance = GovernanceService(db, billing=billing, access_store=access)
        tenant = billing.store.default_tenant()
        if fund:
            billing.wallet.adjust(tenant["id"], amount_micros=fund, direction="credit", reason="seed", idempotency="seed")
        billing.pricing.set_price(
            MODEL, input_per_mtok_micros=1_000_000, output_per_mtok_micros=1_000_000
        )
        if assign:
            data = {"code": "plan", "name": "Plan", "allowed_models": ["openai/*"]}
            data.update(plan_overrides or {})
            plan = governance.create_plan(data)
            governance.assign_plan(tenant["id"], plan["id"])
        key = access.create_key(name="consumer", scopes=["chat.read"], tenant_id=tenant["id"])
        app = create_app(
            GatewayService(store, upstreams={"openai-compatible": upstream}),
            access_store=access, billing_service=billing, governance_service=governance,
        )
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        return client, governance, billing, access, upstream, tenant, {"Authorization": f"Bearer {key['key']}"}

    builders = []

    async def _helper(plan_overrides=None, **kwargs):
        result = await build(plan_overrides, **kwargs)
        builders.append(result[0])
        return result

    yield _helper
    for client in builders:
        await client.aclose()


def _body(model=MODEL, stream=False):
    payload = {"model": model, "messages": [{"role": "user", "content": "hi"}]}
    if stream:
        payload["stream"] = True
    return payload


async def test_model_entitlement_rejects_without_upstream(gov_gateway) -> None:
    client, governance, _billing, _access, upstream, tenant, headers = await gov_gateway(
        {"allowed_models": ["anthropic/*"]}
    )
    response = await client.post("/v1/chat/completions", headers={**headers, "X-Request-Id": "req-ent-1"}, json=_body())
    assert response.status_code == 403, response.text
    body = response.json()
    assert body["error"]["class"] == "model_not_entitled"
    assert response.headers["X-OpenTalos-Request-Id"] == "req-ent-1"
    assert upstream.calls == 0
    denials = governance.denials(tenant["id"], category="model_not_entitled")
    assert denials["denials"] and denials["denials"][0]["request_id"] == "req-ent-1"
    # no upstream-attempted lease or monthly usage
    with governance.store._connect() as connection:
        leases = connection.execute("SELECT * FROM governance_leases").fetchall()
    assert leases == []


async def test_rate_limit_error_contract_and_headers(gov_gateway) -> None:
    client, governance, billing, _access, upstream, tenant, headers = await gov_gateway({"rpm": 1})
    first = await client.post("/v1/chat/completions", headers=headers, json=_body())
    assert first.status_code == 200, first.text
    second = await client.post("/v1/chat/completions", headers={**headers, "X-Request-Id": "req-rate-1"}, json=_body())
    assert second.status_code == 429, second.text
    payload = second.json()
    assert payload["error"]["class"] == "rate_limit_exceeded"
    assert payload["error"]["limit_type"] == "rpm"
    assert payload["error"]["retry_after"] >= 1
    assert second.headers["Retry-After"] == str(payload["error"]["retry_after"])
    assert second.headers["X-RateLimit-Limit"] == "1"
    assert second.headers["X-RateLimit-Remaining"] == "0"
    assert second.headers["X-RateLimit-Reset"].isdigit()
    assert second.headers["X-OpenTalos-Request-Id"] == "req-rate-1"
    assert upstream.calls == 1
    denials = governance.denials(tenant["id"], category="rate_limit_exceeded")
    assert denials["denials"][0]["request_id"] == "req-rate-1"
    # only one charge settled
    with billing.store._connect() as connection:
        charges = connection.execute("SELECT * FROM billing_charges WHERE status = 'settled'").fetchall()
    assert len(charges) == 1


async def test_block_quota_and_wallet_overage(gov_gateway) -> None:
    client, governance, billing, _access, upstream, tenant, headers = await gov_gateway(
        {"monthly_requests": 1, "overage_mode": "block"}
    )
    assert (await client.post("/v1/chat/completions", headers=headers, json=_body())).status_code == 200
    blocked = await client.post("/v1/chat/completions", headers=headers, json=_body())
    assert blocked.status_code == 429, blocked.text
    body = blocked.json()
    assert body["error"]["class"] == "plan_quota_exceeded"
    assert body["error"]["limit_type"] == "monthly_requests"
    assert body["error"]["reset_at"] and body["error"]["plan_code"] == "plan"
    assert blocked.headers["X-Quota-Metric"] == "requests"
    assert blocked.headers["X-Quota-Remaining"] == "0"
    assert upstream.calls == 1
    # switch to wallet mode: overage allowed, billed through wallet
    plan = governance.store.current_plan(tenant["id"])[0]
    governance.update_plan(plan["id"], {"overage_mode": "wallet", "monthly_tokens": 1})
    before = billing.wallet.get_wallet(tenant["id"])["balance_micros"]
    second = await client.post("/v1/chat/completions", headers=headers, json=_body())
    assert second.status_code == 200, second.text
    assert upstream.calls == 2
    after = billing.wallet.get_wallet(tenant["id"])["balance_micros"]
    assert after < before
    usage = governance.usage(tenant["id"])
    assert usage["quotas"]["requests"]["overage"] >= 1
    assert usage["quotas"]["tokens"]["overage"] >= 1


async def test_insufficient_balance_records_denial_and_releases_pending(gov_gateway) -> None:
    client, governance, billing, _access, upstream, tenant, headers = await gov_gateway(
        {"monthly_requests": 10}, fund=0
    )
    response = await client.post(
        "/v1/chat/completions", headers={**headers, "X-Request-Id": "req-wallet-1"}, json=_body()
    )
    assert response.status_code == 402, response.text
    assert response.json()["error"]["class"] == "insufficient_balance"
    assert upstream.calls == 0
    denials = governance.denials(tenant["id"], category="insufficient_balance")
    assert denials["denials"] and denials["denials"][0]["request_id"] == "req-wallet-1"
    with governance.store._connect() as connection:
        lease = connection.execute("SELECT * FROM governance_leases WHERE request_id = 'req-wallet-1'").fetchone()
        usage = connection.execute(
            "SELECT * FROM governance_period_usage WHERE tenant_id = ?", (tenant["id"],)
        ).fetchone()
    assert lease is not None and lease["status"] == "released"
    assert usage is None or usage["requests"] == 0
    assert billing.wallet.get_wallet(tenant["id"])["frozen_micros"] == 0


async def test_streaming_success_and_error_release_concurrency(gov_gateway) -> None:
    client, governance, _billing, _access, upstream, _tenant, headers = await gov_gateway({"max_concurrency": 1})
    async with client.stream(
        "POST", "/v1/chat/completions", headers=headers, json=_body(stream=True)
    ) as response:
        assert response.status_code == 200
        lines = [line async for line in response.aiter_lines() if line]
    assert lines, "stream should yield chunks"
    assert upstream.calls == 1
    # lease settled and concurrency freed; next request works
    with governance.store._connect() as connection:
        lease = connection.execute(
            "SELECT * FROM governance_leases ORDER BY admitted_at DESC LIMIT 1"
        ).fetchone()
    assert lease["status"] == "settled" and lease["tokens"] == 300  # stream usage 100 + 200
    second = await client.post("/v1/chat/completions", headers=headers, json=_body())
    assert second.status_code == 200, second.text


async def test_streaming_upstream_failure_releases_concurrency(gov_gateway) -> None:
    client, governance, _billing, _access, _upstream, _tenant, headers = await gov_gateway(
        {"max_concurrency": 1}, upstream=FailingStreamUpstream()
    )
    try:
        response = await client.post("/v1/chat/completions", headers=headers, json=_body(stream=True))
        # stream errors may return 200 SSE with error event or 502; either way request ends
        assert response.status_code in (200, 502)
    except Exception:  # noqa: BLE001, S110 - stream error may surface client-side
        pass
    with governance.store._connect() as connection:
        lease = connection.execute("SELECT * FROM governance_leases ORDER BY admitted_at DESC LIMIT 1").fetchone()
    assert lease is not None and lease["status"] in {"failed", "settled"}
    # concurrency slot released
    next_response = await client.post("/v1/chat/completions", headers=headers, json=_body())
    assert next_response.status_code == 200, next_response.text


async def test_no_plan_and_local_legacy_requests_skip_governance(gov_gateway) -> None:
    client, governance, billing, _access, upstream, tenant, headers = await gov_gateway(assign=False)
    ok = await client.post("/v1/chat/completions", headers=headers, json=_body())
    assert ok.status_code == 200, ok.text
    assert upstream.calls == 1
    with governance.store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM governance_leases").fetchone()[0] == 0
    # local loopback without key still works and does not create lease
    local = await client.post("/v1/chat/completions", json=_body())
    assert local.status_code == 200, local.text
    with governance.store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM governance_leases").fetchone()[0] == 0
    assert billing.wallet.get_wallet(tenant["id"])["balance_micros"] < 10_000_000


async def test_responses_and_messages_endpoints_enforce_plan(gov_gateway) -> None:
    client, _governance, _billing, _access, upstream, _tenant, headers = await gov_gateway(
        {"allowed_models": ["anthropic/*"]}
    )
    responses = await client.post(
        "/v1/responses", headers=headers, json={"model": MODEL, "input": "hi"}
    )
    assert responses.status_code == 403 and responses.json()["error"]["class"] == "model_not_entitled"
    messages = await client.post(
        "/v1/messages", headers=headers,
        json={"model": MODEL, "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]},
    )
    assert messages.status_code == 403 and messages.json()["error"]["class"] == "model_not_entitled"
    gemini = await client.post(
        f"/v1beta/models/{MODEL}:generateContent", headers=headers,
        json={"contents": [{"role": "user", "parts": [{"text": "hi"}]}]},
    )
    assert gemini.status_code == 403 and gemini.json()["error"]["class"] == "model_not_entitled"
    assert upstream.calls == 0
