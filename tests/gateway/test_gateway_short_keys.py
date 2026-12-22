"""Gateway short-lived key auth + billing gate integration (018 T010/T030)."""

from __future__ import annotations

import datetime

import httpx
import pytest
from billing_platform.service import BillingService
from gateway.service import GatewayService
from gateway_access.store import GatewayAccessStore
from identity_platform.service import IdentityService
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor

from apps.gateway.main import create_app


def _completion(payload, content="ok"):
    return {
        "id": "chatcmpl-short", "object": "chat.completion", "created": 1,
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
        raise AssertionError("not used")


@pytest.fixture
async def short_key_gateway(tmp_path, monkeypatch):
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
    access = GatewayAccessStore(db)
    access.update_sharing(enabled=True, bind_host="127.0.0.1", exposure_warning_acknowledged=True)
    upstream = FakeUpstream()
    identity = IdentityService(db, billing=billing, access_store=access)
    tenant_id = billing.default_tenant_id()
    billing.wallet.adjust(tenant_id, amount_micros=1_000_000, direction="credit", reason="seed", idempotency="seed")
    billing.pricing.set_price(
        "openai/Primary/gpt-4o", input_per_mtok_micros=1_000_000, output_per_mtok_micros=1_000_000
    )
    app = create_app(
        GatewayService(store, upstreams={"openai-compatible": upstream}),
        access_store=access, billing_service=billing,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("203.0.113.10", 12345)),
        base_url="http://test",
    ) as client:
        yield client, identity, billing, access, upstream, tenant_id


def _issuer(identity, tenant_id, **overrides):
    data = {
        "name": "Gateway Issuer", "max_ttl_seconds": 3600,
        "allowed_scopes": ["chat.read"], "allowed_models": ["openai/*"],
        "limits": {"daily_requests": 50},
    }
    data.update(overrides)
    return identity.issuers.create_issuer(tenant_id, data)


async def test_short_key_authenticates_and_is_billed(short_key_gateway) -> None:
    client, identity, billing, _access, upstream, tenant_id = short_key_gateway
    issuer = _issuer(identity, tenant_id)
    key = identity.issuers.create_short_key(tenant_id, {
        "name": "short-run", "ttl_seconds": 600, "allowed_models": ["openai/Primary/gpt-4o"],
        "scopes": ["chat.read"], "limits": {"daily_requests": 10},
    }, issuer_id=issuer["id"])
    response = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key['key']}", "X-Request-Id": "req-short-1"},
        json={"model": "openai/Primary/gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 200, response.text
    assert upstream.calls == 1
    row = billing.store._connect().execute(
        "SELECT * FROM billing_charges WHERE request_id = 'req-short-1'"
    ).fetchone()
    assert row["status"] == "settled" and row["tenant_id"] == tenant_id
    assert billing.wallet.get_wallet(tenant_id)["balance_micros"] == 1_000_000 - 200
    # model ACL enforced for short key
    denied_model = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key['key']}"},
        json={"model": "openai/Primary/other-model", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert denied_model.status_code in (403, 400)


async def test_expired_and_issuer_keys_rejected(short_key_gateway) -> None:
    client, identity, _billing, access, upstream, tenant_id = short_key_gateway
    issuer = _issuer(identity, tenant_id)
    key = identity.issuers.create_short_key(tenant_id, {
        "name": "expired-key", "ttl_seconds": 600, "allowed_models": ["openai/Primary/gpt-4o"],
        "scopes": ["chat.read"], "limits": {"daily_requests": 10},
    }, issuer_id=issuer["id"])
    past = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=5)).isoformat()
    with access._connect() as connection:
        connection.execute("UPDATE gateway_keys SET expires_at = ? WHERE id = ?", (past, key["id"]))
    expired = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key['key']}"},
        json={"model": "openai/Primary/gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert expired.status_code == 401
    # issuer key cannot be used for inference
    issuer_resp = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {issuer['key']}"},
        json={"model": "openai/Primary/gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert issuer_resp.status_code == 403
    assert upstream.calls == 0
