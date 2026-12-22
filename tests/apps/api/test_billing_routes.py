"""Billing API wiring and shared helpers (017 T009)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.billing_routes import create_billing_router
from billing_platform.service import BillingService
from model_platform.control_plane import ControlPlaneStore


@pytest.fixture
def billing_app(tmp_path):
    db_path = tmp_path / "chat.db"
    control_store = ControlPlaneStore(db_path)
    billing = BillingService(db_path, control_store=control_store)
    app = FastAPI()
    app.include_router(create_billing_router(billing))
    return app, billing


@pytest.fixture
async def client(billing_app):
    app, _billing = billing_app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as value:
        yield value


async def test_local_admin_me_and_billing_wiring(client) -> None:
    response = await client.get("/api/billing/auth/me")
    assert response.status_code == 200
    payload = response.json()
    assert payload["local"] is True and payload["role"] == "owner"
    assert payload["tenant"]["is_default"] == 1
    assert "platform.manage" in payload["permissions"]
    tenants = await client.get("/api/billing/tenants")
    assert len(tenants.json()["tenants"]) == 1
