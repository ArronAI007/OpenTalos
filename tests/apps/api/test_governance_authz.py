"""Governance API authorization matrix and cross-tenant isolation (019 US1 T013)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.governance_routes import create_governance_router


@pytest.fixture
async def gov_auth_api(governance_env):
    governance, billing, access, _db = governance_env
    app = FastAPI()
    app.include_router(create_governance_router(governance, billing=billing, access_store=access))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, governance, billing, access


async def test_platform_tenant_roles_and_admin_tenant_key(gov_auth_api) -> None:
    client, governance, billing, access = gov_auth_api
    plan_payload = {"code": "basic", "name": "Basic"}
    # local platform admin works
    assert (await client.post("/api/governance/plans", json=plan_payload)).status_code == 201
    # create default-tenant viewer and non-platform tenant owner
    billing.auth.create_member(
        billing.auth.local_principal(), username="gov-viewer", password="secret1", role="viewer"
    )
    viewer_token = billing.auth.login("gov-viewer", "secret1")["token"]
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}
    tenant = billing.store.default_tenant()
    # viewer can read own plan but cannot manage plans or read audit/config
    own_plan = await client.get(f"/api/governance/tenants/{tenant['id']}/plan", headers=viewer_headers)
    assert own_plan.status_code == 200 and own_plan.json()["plan"] is None
    assert (await client.get("/api/governance/plans", headers=viewer_headers)).status_code == 403
    assert (await client.post("/api/governance/plans", headers=viewer_headers, json={"code": "x1", "name": "X"})).status_code == 403
    assert (await client.get("/api/governance/audit", headers=viewer_headers)).status_code == 403
    # admin.tenant key from default tenant acts as platform admin
    admin_key = access.create_key(name="gov-admin", scopes=["admin.tenant"], tenant_id=tenant["id"])
    key_headers = {"Authorization": f"Bearer {admin_key['key']}"}
    assert (await client.get("/api/governance/plans", headers=key_headers)).status_code == 200
    created = await client.post("/api/governance/plans", headers=key_headers, json={"code": "keyed", "name": "Keyed"})
    assert created.status_code == 201
    # non-platform tenant owner cannot manage plans or read platform audit/config
    other = billing.auth.create_tenant(name="OtherGov", owner_username="other-gov", owner_password="secret1")
    other_token = billing.auth.login("other-gov", "secret1")["token"]
    other_headers = {"Authorization": f"Bearer {other_token}"}
    denied = await client.post("/api/governance/plans", headers=other_headers, json={"code": "nope", "name": "Nope"})
    assert denied.status_code == 403
    assert (await client.get("/api/governance/config", headers=other_headers)).status_code == 403
    # cross-tenant read -> 404 and audit admin.denied
    cross = await client.get(
        f"/api/governance/tenants/{tenant['id']}/plan", headers=other_headers
    )
    assert cross.status_code == 404
    # admin.keys key is not a platform governance key
    keys_only = access.create_key(name="gov-keys-only", scopes=["admin.keys"], tenant_id=tenant["id"])
    assert (await client.get(
        "/api/governance/plans", headers={"Authorization": f"Bearer {keys_only['key']}"}
    )).status_code == 403
    # other tenant owner can read own plan
    own_other = await client.get(f"/api/governance/tenants/{other['id']}/plan", headers=other_headers)
    assert own_other.status_code == 200
    events = governance.audit(tenant_id=other["id"], action="admin.denied")
    assert events and any(e["reason"] in {"cross_tenant_denied", "forbidden_scope"} for e in events)
