"""Guardrail API permission matrix and cross-tenant isolation (020 US1 T011)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.guardrail_routes import create_guardrail_router


@pytest.fixture
async def guardrail_auth_api(guardrail_env):
    guardrail, billing, access, privacy, _plugins, _db = guardrail_env
    app = FastAPI()
    app.include_router(create_guardrail_router(guardrail, billing=billing, access_store=access))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, guardrail, billing, access, privacy


async def test_roles_tenant_isolation_platform_and_admin_keys(guardrail_auth_api) -> None:
    client, _guardrail, billing, access, _privacy = guardrail_auth_api
    tenant = billing.store.default_tenant()
    billing.auth.create_member(
        billing.auth.local_principal(), username="g-viewer", password="secret1", role="viewer"
    )
    viewer_token = billing.auth.login("g-viewer", "secret1")["token"]
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}
    # viewer can read own policies/provider/events but cannot manage or test
    assert (await client.get("/api/guardrails/policies", headers=viewer_headers)).status_code == 200
    assert (await client.get("/api/guardrails/provider", headers=viewer_headers)).status_code == 200
    assert (await client.get("/api/guardrails/events", headers=viewer_headers)).status_code == 200
    assert (await client.post("/api/guardrails/policies", headers=viewer_headers, json={"name": "X"})).status_code == 403
    assert (await client.put("/api/guardrails/provider", headers=viewer_headers, json={})).status_code == 403
    assert (await client.post("/api/guardrails/test", headers=viewer_headers, json={"text": "hi"})).status_code == 403
    # non-platform tenant owner manages own tenant but not platform template/config
    other = billing.auth.create_tenant(name="OtherGuard", owner_username="o-owner", owner_password="secret1")
    other_token = billing.auth.login("o-owner", "secret1")["token"]
    other_headers = {"Authorization": f"Bearer {other_token}"}
    created = await client.post("/api/guardrails/policies", headers=other_headers, json={"name": "OtherPolicy"})
    assert created.status_code == 201, created.text
    assert (await client.get("/api/guardrails/template", headers=other_headers)).status_code == 403
    assert (await client.get("/api/guardrails/config", headers=other_headers)).status_code == 403
    # cross-tenant access 404 + admin.denied
    cross = await client.get(
        f"/api/guardrails/policies?tenant_id={tenant['id']}", headers=other_headers
    )
    assert cross.status_code == 404
    # provider summary readable/own, PUT allowed for owner; template/config platform only
    assert (await client.get("/api/guardrails/provider", headers=other_headers)).status_code == 200
    # admin.tenant key acts as platform admin
    admin_key = access.create_key(name="guard-admin", scopes=["admin.tenant"], tenant_id=tenant["id"])
    key_headers = {"Authorization": f"Bearer {admin_key['key']}"}
    assert (await client.get("/api/guardrails/config", headers=key_headers)).status_code == 200
    assert (await client.put("/api/guardrails/template", headers=key_headers, json={
        "name": "KeyTemplate", "rules": [],
    })).status_code == 200
    # admin.keys key without admin.tenant is not a platform admin
    keys_only = access.create_key(name="guard-keys-only", scopes=["admin.keys"], tenant_id=tenant["id"])
    assert (await client.get(
        "/api/guardrails/config", headers={"Authorization": f"Bearer {keys_only['key']}"}
    )).status_code == 403
    with billing.store._connect() as connection:
        rows = connection.execute(
            "SELECT reason FROM tenant_audit_log WHERE tenant_id = ? AND action = 'admin.denied'",
            (other["id"],),
        ).fetchall()
    assert any(row["reason"] == "cross_tenant_denied" for row in rows)
