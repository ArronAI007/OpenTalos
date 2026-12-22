"""Token Exchange HTTP contract tests (018 T025)."""

from __future__ import annotations

import time

import httpx
import pytest
from fastapi import FastAPI

from apps.api.identity_routes import create_identity_router


@pytest.fixture
async def exchange_api(identity_env):
    identity, billing, access, mock, _db = identity_env
    tenant = billing.store.default_tenant()
    app = FastAPI()
    app.include_router(create_identity_router(identity, access_store=access, billing=billing))
    identity.oidc.update_config(tenant["id"], {
        "name": "Exchange IdP", "issuer": mock.issuer, "client_id": mock.client_id,
        "client_secret": "secret", "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback",
        "enabled": True,
    })
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, identity, tenant, mock


def _jwt(mock, *, jti="api-jti", sub="user-1", exp_offset=300, aud=None):
    now = int(time.time())
    return mock.sign({
        "iss": mock.issuer, "aud": aud or mock.client_id, "sub": sub, "jti": jti,
        "iat": now, "exp": now + exp_offset, "scope": "chat.read",
    })


async def test_token_exchange_http_success_and_errors(exchange_api) -> None:
    client, identity, tenant, mock = exchange_api
    token = _jwt(mock, jti="http-jti")
    ok = await client.post("/api/identity/token/exchange", json={
        "subject_token": token, "ttl_seconds": 300, "name": "api-short",
        "allowed_models": ["openai/gpt-4o"], "scopes": ["chat.read"],
    })
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["key"] and body["source"] == "oidc"
    assert token not in ok.text and "access-token" not in ok.text
    # replay of same jti
    replay = await client.post("/api/identity/token/exchange", json={"subject_token": token})
    assert replay.status_code == 409 and "replay_detected" in replay.text
    # missing token
    missing = await client.post("/api/identity/token/exchange", json={})
    assert missing.status_code == 401
    # expired token
    expired = await client.post("/api/identity/token/exchange", json={
        "subject_token": _jwt(mock, jti="expired-jti", exp_offset=-120),
    })
    assert expired.status_code == 401 and "token_expired" in expired.text
    # admin scope denied
    admin = await client.post("/api/identity/token/exchange", json={
        "subject_token": _jwt(mock, jti="admin-jti", sub="user-2"),
        "scopes": ["admin.keys"],
    })
    assert admin.status_code == 403 and "scope_not_allowed" in admin.text or "admin_scope_denied" in admin.text
    # idempotency via header, duplicate omits plaintext
    token2 = _jwt(mock, jti="idem-jti", sub="user-3")
    first = await client.post(
        "/api/identity/token/exchange",
        headers={"Idempotency-Key": "api-idem"},
        json={"subject_token": token2, "ttl_seconds": 300},
    )
    assert first.status_code == 200 and first.json()["key"]
    second = await client.post(
        "/api/identity/token/exchange",
        headers={"Idempotency-Key": "api-idem"},
        json={"subject_token": token2, "ttl_seconds": 300},
    )
    assert second.status_code == 200
    assert second.json()["duplicate"] is True and "key" not in second.json()
    audits = identity.store.query_audit(tenant["id"])
    assert any(a["action"] == "token_exchange.issued" for a in audits)
    assert any(a["action"] == "token_exchange.denied" for a in audits)
    audit_text = str(audits)
    assert token not in audit_text and token2 not in audit_text
    assert body["key"] not in audit_text
