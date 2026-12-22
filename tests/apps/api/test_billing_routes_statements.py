"""Statement, invoice and close-period API routes (017 US4 T037/T040)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.billing_routes import create_billing_router
from billing_platform.service import BillingService
from model_platform.control_plane import ControlPlaneStore

SNAPSHOT = {
    "priced": True, "source": "fixed", "explicit_free": False,
    "prices": {
        "input_per_mtok_micros": 1_000_000, "output_per_mtok_micros": 1_000_000,
        "cached_per_mtok_micros": 1_000_000, "reasoning_per_mtok_micros": 1_000_000,
    },
    "captured_at": "2026-12-22T00:00:00+00:00",
}


@pytest.fixture
async def env(tmp_path):
    db_path = tmp_path / "chat.db"
    billing = BillingService(db_path, control_store=ControlPlaneStore(db_path))
    app = FastAPI()
    app.include_router(create_billing_router(billing))
    tenant_id = billing.default_tenant_id()
    billing.wallet.deposit(tenant_id, amount_micros=100_000, ref_id="seed-order")
    charge = billing.wallet.reserve(
        tenant_id=tenant_id, key_id="k1", model_requested="m", model_resolved="m",
        request_id="req-statement", snapshot=SNAPSHOT, estimated_micros=5_000,
        reserved_micros=5_000, period_start="2026-12",
    )
    billing.wallet.settle(charge["id"], input_tokens=1000, output_tokens=0, cost_micros=10)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, billing, tenant_id


async def test_close_period_statement_export_and_invoice_flow(env) -> None:
    client, billing, tenant_id = env
    closed = await client.post("/api/billing/periods/close", json={"period_id": "2026-12"})
    assert closed.status_code == 200 and closed.json()["ok"] is True
    statements = (await client.get("/api/billing/statements")).json()["statements"]
    statement = statements[0]
    assert statement["charge_total_micros"] == 1000 and statement["differences"] == []
    exported = await client.get(f"/api/billing/statements/{statement['id']}/export?format=csv")
    assert exported.status_code == 200
    assert exported.text.startswith("\ufeff") and "req-statement" in exported.text
    assert (await client.get(f"/api/billing/statements/{statement['id']}/export?format=pdf")).status_code == 400
    # invoice request + cumulative limit
    invoice = await client.post(
        "/api/billing/invoices",
        json={"statement_id": statement["id"], "amount_micros": 600, "note": "抬头"},
    )
    assert invoice.status_code == 201
    over = await client.post(
        "/api/billing/invoices",
        json={"statement_id": statement["id"], "amount_micros": 500},
    )
    assert over.status_code == 400 and "invoice_amount_exceeded" in over.json()["detail"]
    issued = await client.patch(f"/api/billing/invoices/{invoice.json()['id']}", json={"status": "issued"})
    assert issued.status_code == 200 and issued.json()["status"] == "issued"
    # cross-tenant statement access denied/not found
    tenant_b = (await client.post(
        "/api/billing/tenants",
        json={"name": "B", "owner_username": "b-owner", "owner_password": "secret1"},
    )).json()
    token_b = (await client.post("/api/billing/auth/login", json={"username": "b-owner", "password": "secret1"})).json()["token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}
    denied = await client.get(f"/api/billing/statements/{statement['id']}", headers=headers_b)
    assert denied.status_code == 404
    assert (await client.get("/api/billing/statements", headers=headers_b)).json()["statements"] == []


async def test_close_period_requires_platform_permission(env) -> None:
    client, billing, _tenant_id = env
    billing.auth.create_member(
        billing.auth.local_principal(), username="bill1", password="secret1", role="billing"
    )
    token = (await client.post("/api/billing/auth/login", json={"username": "bill1", "password": "secret1"})).json()["token"]
    denied = await client.post(
        "/api/billing/periods/close",
        json={"period_id": "2026-12"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert denied.status_code == 403
