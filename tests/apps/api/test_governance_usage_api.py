"""Usage API contract, validation and tenant isolation (019 US2 T018)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.governance_routes import create_governance_router


@pytest.fixture
async def usage_api(governance_env):
    governance, billing, access, _db = governance_env
    app = FastAPI()
    app.include_router(create_governance_router(governance, billing=billing, access_store=access))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, governance, billing


async def test_usage_api_contract_and_isolation(usage_api) -> None:
    client, governance, billing = usage_api
    tenant = billing.store.default_tenant()
    plan = governance.create_plan({"code": "starter", "name": "Starter", "monthly_requests": 50})
    governance.assign_plan(tenant["id"], plan["id"])
    ok = await client.get(f"/api/governance/tenants/{tenant['id']}/usage")
    assert ok.status_code == 200, ok.text
    payload = ok.json()
    assert payload["plan"]["code"] == "starter"
    assert payload["quotas"]["requests"]["limit"] == 50
    assert set(payload["quotas"]) == {"requests", "tokens", "cost_micros"}
    assert payload["rate_limits"]["rpm"]["limit"] is None
    assert payload["legacy"] is False
    # period validation
    bad = await client.get(f"/api/governance/tenants/{tenant['id']}/usage?period_id=bad")
    assert bad.status_code == 400 and "invalid_period" in bad.text
    future = await client.get(f"/api/governance/tenants/{tenant['id']}/usage?period_id=2999-01")
    assert future.status_code == 400 and "invalid_period" in future.text
    # tenant member can read own usage, cross-tenant 404
    billing.auth.create_member(
        billing.auth.local_principal(), username="usage-viewer", password="secret1", role="viewer"
    )
    viewer_token = billing.auth.login("usage-viewer", "secret1")["token"]
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}
    assert (await client.get(
        f"/api/governance/tenants/{tenant['id']}/usage", headers=viewer_headers
    )).status_code == 200
    other = billing.auth.create_tenant(name="OtherUsage", owner_username="other-usage", owner_password="secret1")
    other_token = billing.auth.login("other-usage", "secret1")["token"]
    cross = await client.get(
        f"/api/governance/tenants/{tenant['id']}/usage",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert cross.status_code == 404
    # missing tenant for platform
    missing = await client.get("/api/governance/tenants/missing/usage")
    assert missing.status_code == 404 and "tenant_not_found" in missing.text
    # own other tenant usage works
    own = await client.get(
        f"/api/governance/tenants/{other['id']}/usage",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert own.status_code == 200 and own.json()["legacy"] is True
