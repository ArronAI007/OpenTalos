"""Budget, alerts and config API routes (017 US6 T055/T058)."""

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
    billing = BillingService(db_path, control_store=ControlPlaneStore(db_path))
    app = FastAPI()
    app.include_router(create_billing_router(billing))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, billing


async def test_budget_alerts_and_config_permissions(env) -> None:
    client, billing = env
    bad_rule = await client.put(
        "/api/billing/budget",
        json={"monthly_soft_micros": 300, "hard_limit_micros": 100},
    )
    assert bad_rule.status_code == 400
    created = await client.put(
        "/api/billing/budget",
        json={"low_balance_micros": 1_000, "channels": ["inbox"]},
    )
    assert created.status_code == 200
    await client.post("/api/billing/wallet/adjust", json={"amount_micros": 100, "direction": "credit", "reason": "seed"})
    alerts = (await client.get("/api/billing/alerts")).json()["alerts"]
    assert alerts and alerts[0]["rule_kind"] == "low_balance"
    # billing role cannot change config (platform only)
    billing.auth.create_member(billing.auth.local_principal(), username="billcfg", password="secret1", role="billing")
    token = (await client.post("/api/billing/auth/login", json={"username": "billcfg", "password": "secret1"})).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    denied = await client.put("/api/billing/config", json={"billing_timezone": "Asia/Shanghai"}, headers=headers)
    assert denied.status_code == 403
    config_get = await client.get("/api/billing/config", headers=headers)
    assert config_get.status_code == 200 and "billing_timezone" in config_get.json()
    await client.post("/api/billing/auth/logout", headers=headers)
    updated = await client.put(
        "/api/billing/config",
        json={"billing_timezone": "Asia/Shanghai", "default_markup_basis_points": 1000},
    )
    assert updated.status_code == 200
    assert updated.json()["billing_timezone"] == "Asia/Shanghai"
    assert updated.json()["default_markup_basis_points"] == 1000
    invalid_tz = await client.put("/api/billing/config", json={"billing_timezone": "Not/AZone"})
    assert invalid_tz.status_code == 400
