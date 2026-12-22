"""Wallet/ledger API routes and permissions (017 US2 T022/T026)."""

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


async def test_wallet_adjust_ledger_verify_and_permissions(env) -> None:
    client, billing = env
    wallet = (await client.get("/api/billing/wallet")).json()
    assert wallet["balance_micros"] == 0 and wallet["currency"] == "USD"
    adjusted = await client.post(
        "/api/billing/wallet/adjust",
        json={"amount_micros": 5_000_000, "direction": "credit", "reason": "初始额度", "idempotency_key": "adj-1"},
    )
    assert adjusted.status_code == 200 and adjusted.json()["duplicate"] is False
    duplicate = await client.post(
        "/api/billing/wallet/adjust",
        json={"amount_micros": 5_000_000, "direction": "credit", "reason": "初始额度", "idempotency_key": "adj-1"},
    )
    assert duplicate.json()["duplicate"] is True
    assert (await client.get("/api/billing/wallet")).json()["balance_micros"] == 5_000_000
    ledger = (await client.get("/api/billing/ledger")).json()["entries"]
    assert ledger[0]["entry_type"] == "adjust" and ledger[0]["note"] == "初始额度"
    verify = await client.post("/api/billing/wallet/verify")
    assert verify.json()["ok"] is True
    # validation errors
    assert (await client.post("/api/billing/wallet/adjust", json={"amount_micros": -1, "direction": "credit", "reason": "x"})).status_code in (400, 422)
    too_much = await client.post(
        "/api/billing/wallet/adjust",
        json={"amount_micros": 99_000_000, "direction": "debit", "reason": "too much"},
    )
    assert too_much.status_code == 400 and "insufficient_balance" in too_much.json()["detail"]
    # viewer cannot adjust but can read
    billing.auth.create_member(
        billing.auth.local_principal(), username="viewer1", password="secret1", role="viewer"
    )
    token = (await client.post("/api/billing/auth/login", json={"username": "viewer1", "password": "secret1"})).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/api/billing/wallet", headers=headers)).status_code == 200
    denied = await client.post(
        "/api/billing/wallet/adjust",
        json={"amount_micros": 100, "direction": "credit", "reason": "x"},
        headers=headers,
    )
    assert denied.status_code == 403


async def test_tenant_wallet_isolated(env) -> None:
    client, _billing = env
    await client.post(
        "/api/billing/wallet/adjust",
        json={"amount_micros": 9_000_000, "direction": "credit", "reason": "default seed"},
    )
    tenant = (await client.post("/api/billing/tenants", json={"name": "Other", "owner_username": "other-owner", "owner_password": "secret1"})).json()
    token = (await client.post("/api/billing/auth/login", json={"username": "other-owner", "password": "secret1"})).json()["token"]
    other_wallet = (await client.get("/api/billing/wallet", headers={"Authorization": f"Bearer {token}"})).json()
    assert other_wallet["tenant_id"] == tenant["id"]
    assert other_wallet["balance_micros"] == 0
