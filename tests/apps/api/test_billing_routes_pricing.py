"""Pricing and allowance API routes (017 US3 T030/T033)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.billing_routes import create_billing_router
from billing_platform.service import BillingService
from model_platform.control_plane import ControlPlaneStore


@pytest.fixture
async def env(tmp_path):
    db_path = tmp_path / "chat.db"
    control_store = ControlPlaneStore(db_path)
    billing = BillingService(db_path, control_store=control_store)
    app = FastAPI()
    app.include_router(create_billing_router(billing))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, billing


async def test_pricing_routes_and_permissions(env) -> None:
    client, billing = env
    unknown = (await client.get("/api/billing/prices/resolved/gpt-4o")).json()
    assert unknown["priced"] is False
    put = await client.put(
        "/api/billing/prices/gpt-4o",
        json={"input_per_mtok_micros": 1_000_000, "output_per_mtok_micros": 2_000_000},
    )
    assert put.status_code == 200 and put.json()["model_id"] == "gpt-4o"
    resolved = (await client.get("/api/billing/prices/resolved/gpt-4o")).json()
    assert resolved["priced"] is True and resolved["prices"]["input_per_mtok_micros"] == 1_000_000
    prices = (await client.get("/api/billing/prices")).json()["prices"]
    assert len(prices) == 1
    bad = await client.put("/api/billing/prices/bad", json={"input_per_mtok_micros": -1})
    assert bad.status_code in (400, 422)
    # billing role can read prices but not manage them
    billing.auth.create_member(
        billing.auth.local_principal(), username="bill1", password="secret1", role="billing"
    )
    token = (await client.post("/api/billing/auth/login", json={"username": "bill1", "password": "secret1"})).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/api/billing/prices", headers=headers)).status_code == 200
    denied = await client.put(
        "/api/billing/prices/gpt-4o",
        json={"input_per_mtok_micros": 1},
        headers=headers,
    )
    assert denied.status_code == 403


async def test_allowance_routes(env) -> None:
    client, billing = env
    created = await client.post(
        "/api/billing/allowances",
        json={"kind": "amount", "total_micros": 50_000, "note": "新客"},
    )
    assert created.status_code == 201 and created.json()["total_micros"] == 50_000
    listed = (await client.get("/api/billing/allowances")).json()
    assert len(listed["allowances"]) == 1
    rules = await client.put(
        "/api/billing/allowances/rules",
        json={"rules": [{"rule_id": "monthly", "kind": "amount", "amount_micros": 100_000, "period_type": "monthly"}]},
    )
    assert rules.status_code == 200 and rules.json()["rules"][0]["rule_id"] == "monthly"
    revoked = await client.delete(f"/api/billing/allowances/{created.json()['id']}")
    assert revoked.status_code == 200 and revoked.json()["status"] == "revoked"
    bad = await client.post("/api/billing/allowances", json={"kind": "amount", "total_micros": 0})
    assert bad.status_code == 400
    # viewer cannot grant or revoke
    billing.auth.create_member(billing.auth.local_principal(), username="viewer2", password="secret1", role="viewer")
    token = (await client.post("/api/billing/auth/login", json={"username": "viewer2", "password": "secret1"})).json()["token"]
    denied = await client.post(
        "/api/billing/allowances",
        json={"kind": "amount", "total_micros": 100},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert denied.status_code == 403
