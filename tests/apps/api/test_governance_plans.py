"""Governance plan/assignment HTTP contract tests (019 US1 T012)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.governance_routes import create_governance_router


@pytest.fixture
async def gov_api(governance_env):
    governance, billing, access, _db = governance_env
    app = FastAPI()
    app.include_router(create_governance_router(governance, billing=billing, access_store=access))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, governance, billing, access


def _plan_body(**overrides):
    data = {
        "code": "pro", "name": "Pro", "allowed_models": ["openai/*"],
        "monthly_requests": 100, "rpm": 60, "overage_mode": "block",
    }
    data.update(overrides)
    return data


async def test_plan_and_assignment_api_contract(gov_api) -> None:
    client, _governance, billing, _access = gov_api
    tenant = billing.store.default_tenant()
    created = await client.post("/api/governance/plans", json=_plan_body())
    assert created.status_code == 201, created.text
    plan = created.json()
    assert plan["code"] == "pro" and plan["monthly_requests"] == 100
    duplicate = await client.post("/api/governance/plans", json=_plan_body())
    assert duplicate.status_code == 409 and "plan_code_conflict" in duplicate.text
    invalid = await client.post("/api/governance/plans", json=_plan_body(code="Bad Code"))
    assert invalid.status_code == 400 and "invalid_plan" in invalid.text
    unknown = await client.post("/api/governance/plans", json={**_plan_body(), "unknown": 1})
    assert unknown.status_code == 422
    listed = await client.get("/api/governance/plans")
    assert listed.status_code == 200 and len(listed.json()["plans"]) == 1
    got = await client.get(f"/api/governance/plans/{plan['id']}")
    assert got.status_code == 200
    patched = await client.patch(f"/api/governance/plans/{plan['id']}", json={"name": "Pro2", "monthy_requests": 3})
    assert patched.status_code == 422
    patched = await client.patch(f"/api/governance/plans/{plan['id']}", json={"name": "Pro2"})
    assert patched.status_code == 200 and patched.json()["name"] == "Pro2"
    missing = await client.get("/api/governance/plans/nope")
    assert missing.status_code == 404 and "plan_not_found" in missing.text
    # assignment lifecycle
    assigned = await client.put(f"/api/governance/tenants/{tenant['id']}/plan", json={"plan_id": plan["id"], "reason": "go"})
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["plan"]["id"] == plan["id"] and assigned.json()["duplicate"] is False
    dup = await client.put(f"/api/governance/tenants/{tenant['id']}/plan", json={"plan_id": plan["id"]})
    assert dup.status_code == 200 and dup.json()["duplicate"] is True
    current = await client.get(f"/api/governance/tenants/{tenant['id']}/plan")
    assert current.status_code == 200 and current.json()["plan"]["id"] == plan["id"]
    history = await client.get(f"/api/governance/tenants/{tenant['id']}/plan/history")
    assert history.status_code == 200 and len(history.json()["assignments"]) == 1
    removed = await client.put(f"/api/governance/tenants/{tenant['id']}/plan", json={"plan_id": None})
    assert removed.status_code == 200 and removed.json()["legacy"] is True
    # archive contract
    archived = await client.post(f"/api/governance/plans/{plan['id']}/archive")
    assert archived.status_code == 200 and archived.json()["status"] == "archived"
    patch_archived = await client.patch(f"/api/governance/plans/{plan['id']}", json={"name": "x"})
    assert patch_archived.status_code == 409 and "plan_archived" in patch_archived.text
