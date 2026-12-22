"""Tenant hard limit, suspended tenant and key limit precedence (017 US6 T054)."""

from __future__ import annotations

import httpx
import pytest

from apps.gateway.main import create_app
from billing_platform.service import BillingService
from gateway.service import GatewayService
from gateway_access.store import GatewayAccessStore
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


class OkUpstream:
    def __init__(self):
        self.calls = 0

    async def complete(self, resolved, payload):
        self.calls += 1
        return {
            "id": "chatcmpl-test", "object": "chat.completion", "created": 1,
            "model": payload.get("model"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 100, "total_tokens": 200},
        }

    async def stream(self, resolved, payload):
        raise AssertionError("not used")


def _setup(tmp_path, monkeypatch):
    db = tmp_path / "gateway.db"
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
    tenant_id = billing.default_tenant_id()
    billing.wallet.adjust(tenant_id, amount_micros=10_000_000, direction="credit", reason="seed", idempotency="seed")
    billing.pricing.set_price(
        "openai/Primary/gpt-4o",
        input_per_mtok_micros=1_000_000,
        output_per_mtok_micros=1_000_000,
    )
    upstream = OkUpstream()
    service = GatewayService(store, upstreams={"openai-compatible": upstream})
    return store, billing, tenant_id, upstream, service


def _body():
    return {"model": "openai/Primary/gpt-4o", "messages": [{"role": "user", "content": "hi"}]}


async def test_tenant_hard_limit_returns_429(tmp_path, monkeypatch) -> None:
    store, billing, tenant_id, upstream, service = _setup(tmp_path, monkeypatch)
    billing.alerts.set_rule(tenant_id, {"hard_limit_micros": 50, "channels": ["inbox"]})
    app = create_app(service, billing_service=billing)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/v1/chat/completions", json=_body())
    assert response.status_code == 429
    assert response.json()["error"]["class"] == "budget_exhausted"
    assert upstream.calls == 0
    assert billing.wallet.get_wallet(tenant_id)["balance_micros"] == 10_000_000


async def test_suspended_tenant_returns_403(tmp_path, monkeypatch) -> None:
    store, billing, tenant_id, upstream, service = _setup(tmp_path, monkeypatch)
    billing.auth.update_tenant(billing.auth.local_principal(), tenant_id, status="suspended")
    app = create_app(service, billing_service=billing)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/v1/chat/completions", json=_body())
    assert response.status_code == 403
    assert response.json()["error"]["class"] == "tenant_suspended"
    assert upstream.calls == 0


async def test_key_limit_and_tenant_limit_both_enforced(tmp_path, monkeypatch) -> None:
    store, billing, tenant_id, upstream, service = _setup(tmp_path, monkeypatch)
    access = GatewayAccessStore(store.path)
    key = access.create_key(name="limited", scopes=["chat.read"], monthly_requests=2)
    app = create_app(service, access_store=access, billing_service=billing)
    headers = {"Authorization": f"Bearer {key['key']}"}
    # tenant hard limit blocks even keys with budget remaining
    billing.alerts.set_rule(tenant_id, {"hard_limit_micros": 50, "channels": ["inbox"]})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        first = await client.post("/v1/chat/completions", headers=headers, json=_body())
        assert first.status_code == 429 and first.json()["error"]["class"] == "budget_exhausted"
    # lift tenant limit; key limit still applies on the second request
    billing.alerts.set_rule(tenant_id, {"hard_limit_micros": None, "channels": ["inbox"]})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        ok = await client.post("/v1/chat/completions", headers=headers, json=_body())
        assert ok.status_code == 200
        second = await client.post("/v1/chat/completions", headers=headers, json=_body())
        assert second.status_code == 429
