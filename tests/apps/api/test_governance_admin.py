"""Governance denials/audit/config API tests (019 US4 T029)."""

from __future__ import annotations

import httpx
import pytest
from billing_platform.auth import BillingError
from fastapi import FastAPI

from apps.api.governance_routes import create_governance_router


@pytest.fixture
async def gov_admin_api(governance_env):
    governance, billing, access, _db = governance_env
    app = FastAPI()
    app.include_router(create_governance_router(governance, billing=billing, access_store=access))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, governance, billing, access


async def test_denials_audit_and_config_api_contract(gov_admin_api) -> None:
    client, governance, billing, _access = gov_admin_api
    tenant = billing.store.default_tenant()
    created = await client.post("/api/governance/plans", json={"code": "ops", "name": "Ops"})
    assert created.status_code == 201
    plan_id = created.json()["id"]
    assigned = await client.put(f"/api/governance/tenants/{tenant['id']}/plan", json={"plan_id": plan_id})
    assert assigned.status_code == 200
    key = _access.create_key(name="ops-key", scopes=["chat.read"], tenant_id=tenant["id"])
    principal = _access.authenticate(f"Bearer {key['key']}")
    governance.gate.record_denial(
        request_id="deny-1", tenant_id=tenant["id"], key_id=principal["id"], model="m",
        category="rate_limit_exceeded", limit_type="rpm", http_status=429, retry_after=5,
    )
    governance.record_billing_denial(
        principal, "m", "deny-2", BillingError("insufficient balance", status_code=402, code="insufficient_balance")
    )
    denials = await client.get(f"/api/governance/tenants/{tenant['id']}/denials")
    assert denials.status_code == 200, denials.text
    payload = denials.json()
    assert payload["summary"]["rate_limit_exceeded"] == 1
    assert payload["summary"]["insufficient_balance"] == 1
    assert {d["request_id"] for d in payload["denials"]} == {"deny-1", "deny-2"}
    filtered = await client.get(
        f"/api/governance/tenants/{tenant['id']}/denials", params={"category": "rate_limit_exceeded"}
    )
    assert filtered.status_code == 200 and len(filtered.json()["denials"]) == 1
    bad_category = await client.get(
        f"/api/governance/tenants/{tenant['id']}/denials", params={"category": "nope"}
    )
    assert bad_category.status_code == 400 and "invalid_denial_filter" in bad_category.text
    # audit: default platform events; tenant scoped; invalid filters
    audit_platform = await client.get("/api/governance/audit")
    assert audit_platform.status_code == 200, audit_platform.text
    assert any(e["action"] == "plan.created" for e in audit_platform.json()["audit"])
    audit_tenant = await client.get(
        "/api/governance/audit", params={"tenant_id": tenant["id"], "include_platform": "true"}
    )
    assert audit_tenant.status_code == 200
    events = audit_tenant.json()["audit"]
    assert any(e["tenant_id"] is None for e in events)
    assert any(e["action"] == "plan.assigned" and e["tenant_id"] == tenant["id"] for e in events)
    bad_audit = await client.get("/api/governance/audit", params={"from": "not-a-date"})
    assert bad_audit.status_code == 400 and "invalid_filter" in bad_audit.text
    # config get/put validation and audit
    config = await client.get("/api/governance/config")
    assert config.status_code == 200 and config.json() == {
        "quota_alert_thresholds": [80, 100], "stale_lease_seconds": 900,
    }
    updated = await client.put(
        "/api/governance/config", json={"quota_alert_thresholds": [50, 90, 100]}
    )
    assert updated.status_code == 200 and updated.json()["quota_alert_thresholds"] == [50, 90, 100]
    bad_config = await client.put("/api/governance/config", json={"quota_alert_thresholds": [90, 50]})
    assert bad_config.status_code == 400 and "invalid_governance_config" in bad_config.text
    unknown_config = await client.put("/api/governance/config", json={"extra": 1})
    assert unknown_config.status_code == 422
    audit_config = await client.get("/api/governance/audit", params={"action": "governance.config.update"})
    assert audit_config.status_code == 200 and audit_config.json()["audit"]
    # secret-like content never appears in denial/audit responses
    assert key["key"] not in denials.text and key["key"] not in audit_tenant.text


async def test_admin_api_tenant_permissions_for_denials_audit_config(gov_admin_api) -> None:
    client, _governance, billing, _access = gov_admin_api
    tenant = billing.store.default_tenant()
    other = billing.auth.create_tenant(name="OtherAdmin", owner_username="other-admin", owner_password="secret1")
    other_token = billing.auth.login("other-admin", "secret1")["token"]
    other_headers = {"Authorization": f"Bearer {other_token}"}
    # own denials allowed, cross-tenant 404
    own = await client.get(f"/api/governance/tenants/{other['id']}/denials", headers=other_headers)
    assert own.status_code == 200
    cross = await client.get(f"/api/governance/tenants/{tenant['id']}/denials", headers=other_headers)
    assert cross.status_code == 404
    assert (await client.get("/api/governance/audit", headers=other_headers)).status_code == 403
    assert (await client.get("/api/governance/config", headers=other_headers)).status_code == 403
    assert (await client.put(
        "/api/governance/config", headers=other_headers, json={"stale_lease_seconds": 600}
    )).status_code == 403
