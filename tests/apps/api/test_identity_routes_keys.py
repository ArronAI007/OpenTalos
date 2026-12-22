"""Issuer and short key API contract tests (018 T032)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.identity_routes import create_identity_router


@pytest.fixture
async def keys_api(identity_env):
    identity, billing, access, _mock, _db = identity_env
    app = FastAPI()
    app.include_router(create_identity_router(identity, access_store=access, billing=billing))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, identity, billing, access


async def test_issuer_and_short_key_endpoints_contract(keys_api) -> None:
    client, identity, billing, _access = keys_api
    created = await client.post("/api/identity/issuers", json={
        "name": "api-issuer", "max_ttl_seconds": 7200, "allowed_models": ["openai/*"],
        "allowed_scopes": ["chat.read", "models.read"], "limits": {"daily_requests": 100},
    })
    assert created.status_code == 201
    issuer = created.json()
    issuer_headers = {"Authorization": f"Bearer {issuer['key']}"}
    listed = await client.get("/api/identity/issuers")
    assert listed.status_code == 200 and len(listed.json()["issuers"]) == 1
    assert "key_hash" not in listed.text and issuer["key"] not in listed.text
    # defaults to 900s and caps at issuer max
    key = await client.post("/api/identity/keys", headers=issuer_headers, json={
        "name": "default-ttl", "limits": {"daily_requests": 50},
    })
    assert key.status_code == 201, key.text
    short = key.json()
    assert short["source"] == "issuer" and short["expires_at"]
    # update issuer partial preserves allowed scopes? toggle cascade
    patched = await client.patch(f"/api/identity/issuers/{issuer['id']}", json={"cascade_derived": False})
    assert patched.status_code == 200 and patched.json()["cascade_derived"] is False
    # rotate with grace then bulk revoke by issuer
    rotated = await client.post(
        f"/api/identity/keys/{short['id']}/rotate", headers=issuer_headers,
        json={"grace_seconds": 60, "ttl_seconds": 300},
    )
    assert rotated.status_code == 200 and rotated.json()["key"]
    new_id = rotated.json()["id"]
    expiring = await client.get("/api/identity/keys/expiring?within_seconds=3600")
    assert expiring.status_code == 200
    bulk = await client.post("/api/identity/keys/bulk-revoke", json={"issuer_id": issuer["id"]})
    assert bulk.status_code == 200 and bulk.json()["revoked"] >= 2
    # revoke idempotent and unknown key 404
    again = await client.delete(f"/api/identity/keys/{new_id}")
    assert again.status_code == 200 and again.json()["duplicate"] is True
    missing = await client.delete("/api/identity/keys/not-found")
    assert missing.status_code == 404
    # issuer revoke endpoint
    revoked = await client.delete(f"/api/identity/issuers/{issuer['id']}")
    assert revoked.status_code == 200 and revoked.json()["ok"] is True
    assert identity.store.query_audit(billing.default_tenant_id())
