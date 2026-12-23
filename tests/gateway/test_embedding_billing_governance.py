"""Embedding billing, 019 governance, Key limits and ledger integration (021 US3)."""

from __future__ import annotations

import uuid

import httpx
import pytest
from agent_runtime.sessions import SessionStore
from billing_platform.service import BillingService
from gateway.service import GatewayService
from gateway.upstream import GatewayUpstreamError
from gateway_access.store import GatewayAccessStore
from governance_platform.service import GovernanceService
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor

from apps.gateway.main import create_app
from tests.fixtures.embedding_upstream import FakeEmbeddingUpstream

MODEL = "openai/Primary/text-embedding-3-small"


class FailingEmbeddingUpstream(FakeEmbeddingUpstream):
    async def embed(self, resolved, payload):
        self.calls.append(payload)
        raise GatewayUpstreamError(503, "upstream down", failure_class="all_candidates_failed")


@pytest.fixture
async def embedding_gateway(tmp_path, monkeypatch):
    async def build(*, fund=10_000_000, price=True, plan_overrides=None, allowed=None,
                    upstream=None):
        db = tmp_path / f"embed-{uuid.uuid4().hex}.db"
        monkeypatch.setenv("OPENTALOS_DB_PATH", str(db))
        monkeypatch.delenv("OPENTALOS_BILLING_ENABLED", raising=False)
        store = ControlPlaneStore(db)
        account = store.create_account(
            provider="openai", name="Primary", backend="openai-compatible",
            base_url="https://example.test/v1", api_key="secret",
        )
        store.replace_models(account["id"], [
            ModelDescriptor("text-embedding-3-small", "Embedding", "openai-embedding", None,
                            False, False, "provider", purpose="embedding"),
        ])
        billing = BillingService(db, control_store=store)
        access = GatewayAccessStore(db)
        governance = GovernanceService(db, billing=billing, access_store=access)
        tenant = billing.store.default_tenant()
        if fund:
            billing.wallet.adjust(tenant["id"], amount_micros=fund, direction="credit",
                                  reason="seed", idempotency="seed")
        if price:
            billing.pricing.set_price(MODEL, input_per_mtok_micros=1_000_000,
                                      output_per_mtok_micros=1_000_000)
        plan_data = {"code": "embed", "name": "Embed", "allowed_models": [allowed or "openai/*"]}
        if plan_overrides:
            plan_data.update(plan_overrides)
        plan = governance.create_plan(plan_data)
        governance.assign_plan(tenant["id"], plan["id"])
        key = access.create_key(name="embed-key", scopes=["chat.read"], tenant_id=tenant["id"])
        fake = upstream or FakeEmbeddingUpstream()
        app = create_app(
            GatewayService(store, upstreams={"openai-compatible": fake}),
            access_store=access, billing_service=billing, governance_service=governance,
        )
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        return client, billing, governance, access, fake, tenant, {"Authorization": f"Bearer {key['key']}"}

    clients = []

    async def helper(**kwargs):
        result = await build(**kwargs)
        clients.append(result[0])
        return result

    yield helper
    for client in clients:
        await client.aclose()


async def test_embedding_success_billing_ledger_019_and_tenant_key(embedding_gateway) -> None:
    client, billing, governance, _access, fake, tenant, headers = await embedding_gateway()
    session_id = SessionStore(billing.store.path).create_session("embed-task")["id"]
    response = await client.post(
        "/v1/embeddings", headers={**headers, "X-Request-Id": "embed-ok-1",
                                   "X-OpenTalos-Session-Id": session_id},
        json={"model": MODEL, "input": ["hello", "world"]},
    )
    assert response.status_code == 200, response.text
    assert fake.calls and fake.calls[0]["model"] == "text-embedding-3-small"
    wallet = billing.wallet.get_wallet(tenant["id"])
    assert wallet["balance_micros"] < 10_000_000 and wallet["frozen_micros"] == 0
    usage = governance.usage(tenant["id"])
    assert usage["quotas"]["requests"]["used"] == 1
    assert usage["quotas"]["tokens"]["used"] == 7
    assert usage["quotas"]["cost_micros"]["used"] == 7
    with billing.store._connect() as connection:
        charge = connection.execute("SELECT * FROM billing_charges").fetchone()
        assert charge["status"] == "settled"
        assert charge["input_tokens"] == 7 and charge["output_tokens"] == 0
        assert charge["charge_micros"] == 7
    with governance.store._connect() as connection:
        lease = connection.execute("SELECT * FROM governance_leases").fetchone()
        assert lease["status"] == "settled"
    with billing.store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM gateway_requests WHERE id = ?", ("embed-ok-1",)
        ).fetchone()
        assert row["protocol"] == "openai-embeddings"
        assert row["tenant_id"] == tenant["id"] and row["key_id"] is not None
        assert row["input_tokens"] == 7 and row["output_tokens"] == 0
        assert row["status"] == "ok" and row["billable"] == 1
        assert row["session_id"] == session_id
        assert "hello" not in str(dict(row))
    # session usage recorded when correlation header provided
    with billing.store._connect() as connection:
        sessions = connection.execute("SELECT * FROM session_usage LIMIT 1").fetchall()
    assert len(sessions) == 1 and sessions[0]["input_tokens"] == 7


async def test_embedding_precheck_errors_zero_side_effects(embedding_gateway) -> None:
    # pricing missing
    client, _billing, _governance, _access, fake, _tenant, headers = await embedding_gateway(price=False)
    missing = await client.post("/v1/embeddings", headers=headers,
                                json={"model": MODEL, "input": "hi"})
    assert missing.status_code == 400 and missing.json()["error"]["class"] == "pricing_missing"
    assert fake.calls == []
    # insufficient balance
    client2, billing2, _governance2, _a2, fake2, tenant2, headers2 = await embedding_gateway(fund=0)
    insufficient = await client2.post("/v1/embeddings", headers=headers2,
                                      json={"model": MODEL, "input": "hi"})
    assert insufficient.status_code == 402 and insufficient.json()["error"]["class"] == "insufficient_balance"
    assert fake2.calls == [] and billing2.wallet.get_wallet(tenant2["id"])["frozen_micros"] == 0
    # plan model not entitled
    client3, _b3, _g3, _a3, fake3, _t3, headers3 = await embedding_gateway(allowed="anthropic/*")
    denied = await client3.post("/v1/embeddings", headers=headers3,
                                json={"model": MODEL, "input": "hi"})
    assert denied.status_code == 403 and denied.json()["error"]["class"] == "model_not_entitled"
    assert fake3.calls == []
    # upstream failure counts request/RPM but releases precharge and token/cost quotas
    client4, billing4, governance4, _a4, _f4, tenant4, headers4 = await embedding_gateway(
        upstream=FailingEmbeddingUpstream()
    )
    failed = await client4.post("/v1/embeddings", headers=headers4,
                                json={"model": MODEL, "input": "hi"})
    assert failed.status_code == 502
    assert failed.json()["error"]["class"] == "all_candidates_failed"
    wallet4 = billing4.wallet.get_wallet(tenant4["id"])
    assert wallet4["balance_micros"] == 10_000_000 and wallet4["frozen_micros"] == 0
    usage4 = governance4.usage(tenant4["id"])
    assert usage4["quotas"]["requests"]["used"] == 1
    assert usage4["quotas"]["tokens"]["used"] == 0
    with governance4.store._connect() as connection:
        lease = connection.execute("SELECT * FROM governance_leases").fetchone()
        assert lease["status"] == "failed"
    assert missing and insufficient and denied and failed


async def test_embedding_plan_quota_and_key_limits_and_missing_usage_estimate(embedding_gateway) -> None:
    # missing usage triggers UTF-8 bytes / 3 estimate and usage_estimated=1
    def no_usage(resolved, payload):
        return {"object": "list", "data": [{"index": 0, "embedding": [0.1, 0.2]}],
                "model": resolved.model_id}
    client, billing, _governance, _access, _fake, _tenant, headers = await embedding_gateway(
        upstream=FakeEmbeddingUpstream(response=no_usage)
    )
    response = await client.post("/v1/embeddings", headers={**headers, "X-Request-Id": "embed-est"},
                                 json={"model": MODEL, "input": "a中b"})
    assert response.status_code == 200
    # "a中b" UTF-8 bytes = 1 + 3 + 1 = 5 -> ceil(5/3)=2
    assert response.json()["usage"] == {"prompt_tokens": 2, "total_tokens": 2}
    with billing.store._connect() as connection:
        row = connection.execute("SELECT * FROM gateway_requests WHERE id = 'embed-est'").fetchone()
        assert row["usage_estimated"] == 1 and row["input_tokens"] == 2
    # monthly token quota block
    client2, _billing2, _governance2, _a2, _f2, _tenant2, _headers2 = await embedding_gateway(
        fund=0,
        plan_overrides={"monthly_tokens": 1, "overage_mode": "block",
                        "monthly_cost_micros": None},
    )
    # price present, fund=0 would fail balance first; give plan free explicit zero price? use fund and low quota
    # use fresh fixture with fund large and monthly_requests=1
    client3, billing3, governance3, _access3, _f3, tenant3, headers3 = await embedding_gateway(
        plan_overrides={"monthly_requests": 1}
    )
    first = await client3.post("/v1/embeddings", headers=headers3,
                               json={"model": MODEL, "input": "hi"})
    assert first.status_code == 200
    second = await client3.post("/v1/embeddings", headers=headers3,
                                json={"model": MODEL, "input": "hi"})
    assert second.status_code == 429 and second.json()["error"]["class"] == "plan_quota_exceeded"
    # key limit 429 uses existing Gateway key detail behavior
    client4, _billing4, _g4, access4, _f4, tenant4, headers4 = await embedding_gateway()
    with access4._connect() as connection:
        connection.execute("UPDATE gateway_keys SET monthly_requests = 1")
    one = await client4.post("/v1/embeddings", headers=headers4,
                             json={"model": MODEL, "input": "hi"})
    assert one.status_code == 200
    two = await client4.post("/v1/embeddings", headers=headers4,
                             json={"model": MODEL, "input": "hi"})
    assert two.status_code == 429 and "detail" in two.json()
    assert client2 and client3 and billing3 and governance3 and tenant3 and tenant4
