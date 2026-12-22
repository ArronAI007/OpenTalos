"""Endpoint authorization matrix and cross-tenant isolation (018 T038)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.identity_routes import create_identity_router


@pytest.fixture
async def authz_api(identity_env):
    identity, billing, access, _mock, _db = identity_env
    app = FastAPI()
    app.include_router(create_identity_router(identity, access_store=access, billing=billing))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, identity, billing, access


async def test_member_role_matrix_and_cross_tenant(authz_api) -> None:
    client, identity, billing, access = authz_api
    tenant = billing.store.default_tenant()
    for role, allowed in [
        ("owner", True), ("admin", True), ("billing", False), ("member", False), ("viewer", False),
    ]:
        billing.auth.create_member(
            billing.auth.local_principal(), username=f"user-{role}", password="secret1", role=role
        )
        token = billing.auth.login(f"user-{role}", "secret1")["token"]
        headers = {"Authorization": f"Bearer {token}"}
        response = await client.get("/api/identity/issuers", headers=headers)
        assert (response.status_code == 200) is allowed, (role, response.status_code, response.text)
        if not allowed:
            assert response.status_code == 403
    # admin key without required scope cannot list issuers; with admin.issuers can
    bad_key = access.create_key(name="no-issuer-scope", scopes=["admin.keys"], tenant_id=tenant["id"])
    denied = await client.get("/api/identity/issuers", headers={"Authorization": f"Bearer {bad_key['key']}"})
    assert denied.status_code == 403
    good_key = access.create_key(name="issuer-scope", scopes=["admin.issuers"], tenant_id=tenant["id"])
    allowed = await client.get("/api/identity/issuers", headers={"Authorization": f"Bearer {good_key['key']}"})
    assert allowed.status_code == 200
    # non-platform tenant owner cannot read another tenant's identity resources
    other = billing.auth.create_tenant(name="OtherCo", owner_username="other-owner", owner_password="secret1")
    other_token = billing.auth.login("other-owner", "secret1")["token"]
    other_headers = {"Authorization": f"Bearer {other_token}"}
    cross = await client.get(
        f"/api/identity/keys?tenant_id={tenant['id']}", headers=other_headers
    )
    assert cross.status_code == 404
    cross_issuers = await client.post(
        f"/api/identity/issuers?tenant_id={tenant['id']}", headers=other_headers,
        json={"name": "cross", "max_ttl_seconds": 3600, "allowed_models": ["m"]},
    )
    assert cross_issuers.status_code == 404
    events = identity.store.query_audit(other["id"])
    assert any(e["action"] == "admin.denied" for e in events)
