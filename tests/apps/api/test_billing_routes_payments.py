"""Orders, callbacks, refunds, reconciliation API routes (017 US5 T045/T050)."""

from __future__ import annotations

import hashlib
import hmac
import json

import httpx
import pytest
from fastapi import FastAPI

from apps.api.billing_routes import create_billing_router
from billing_platform.auth import BillingError
from billing_platform.payments import PaymentPayloadError, PaymentSignatureError, ProviderEvent, ProviderRegistry
from billing_platform.service import BillingService
from model_platform.control_plane import ControlPlaneStore


class FakeProvider:
    name = "fake"

    def __init__(self) -> None:
        self.secret = b"api-test-secret"

    def create_order(self, order):
        return {"provider_order_id": f"fake-{order['id'][:6]}", "redirect_url": "https://pay.example.test/x"}

    def sign(self, body: bytes) -> str:
        return hmac.new(self.secret, body, hashlib.sha256).hexdigest()

    def verify_callback(self, headers, body):
        if not hmac.compare_digest(str(headers.get("x-fake-signature", "")), self.sign(body)):
            raise PaymentSignatureError("bad signature")
        try:
            data = json.loads(body)
        except Exception as error:  # noqa: BLE001
            raise PaymentPayloadError("bad json") from error
        return ProviderEvent(
            provider_event_id=str(data["event_id"]),
            event_type=str(data.get("event_type", "paid")),
            amount_micros=int(data.get("amount_micros") or 0),
            currency=str(data.get("currency", "USD")),
            provider_order_id=str(data.get("provider_order_id") or ""),
            external_txn_id=data.get("external_txn_id"),
        )

    def refund(self, order, amount_micros):
        return {"status": "refunded"}


@pytest.fixture
async def env(tmp_path):
    db_path = tmp_path / "chat.db"
    registry = ProviderRegistry()
    provider = FakeProvider()
    registry.register(provider)
    billing = BillingService(db_path, control_store=ControlPlaneStore(db_path), providers=registry)
    app = FastAPI()
    app.include_router(create_billing_router(billing))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, billing, provider


async def _member_token(client, billing, username: str, role: str) -> dict[str, str]:
    billing.auth.create_member(billing.auth.local_principal(), username=username, password="secret1", role=role)
    token = (await client.post("/api/billing/auth/login", json={"username": username, "password": "secret1"})).json()["token"]
    return {"Authorization": f"Bearer {token}"}


async def test_order_permissions_confirm_and_refund(env) -> None:
    client, billing, _provider = env
    member_headers = await _member_token(client, billing, "member1", "member")
    created = await client.post(
        "/api/billing/orders",
        json={"amount_micros": 1_000_000, "method": "manual", "note": "bank"},
        headers=member_headers,
    )
    assert created.status_code == 201
    order = created.json()
    denied = await client.post(
        f"/api/billing/orders/{order['id']}/confirm",
        json={"external_txn_id": "txn-1", "amount_micros": 1_000_000},
        headers=member_headers,
    )
    assert denied.status_code == 403
    billing_headers = await _member_token(client, billing, "bill1", "billing")
    mismatch = await client.post(
        f"/api/billing/orders/{order['id']}/confirm",
        json={"external_txn_id": "txn-1", "amount_micros": 900_000},
        headers=billing_headers,
    )
    assert mismatch.status_code == 400 and "order_amount_mismatch" in mismatch.json()["detail"]
    confirmed = await client.post(
        f"/api/billing/orders/{order['id']}/confirm",
        json={"external_txn_id": "txn-1", "amount_micros": 1_000_000},
        headers=billing_headers,
    )
    assert confirmed.status_code == 200 and confirmed.json()["order"]["status"] == "paid"
    assert (await client.get("/api/billing/wallet", headers=billing_headers)).json()["balance_micros"] == 1_000_000
    refunded = await client.post(
        f"/api/billing/orders/{order['id']}/refund",
        json={"amount_micros": 400_000, "reason": "part"},
        headers=billing_headers,
    )
    assert refunded.status_code == 200 and refunded.json()["wallet"]["deducted_micros"] == 400_000
    over = await client.post(
        f"/api/billing/orders/{order['id']}/refund",
        json={"amount_micros": 700_000},
        headers=billing_headers,
    )
    assert over.status_code == 400 and "refund_exceeds_order" in over.json()["detail"]
    refunds = (await client.get("/api/billing/refunds", headers=billing_headers)).json()["refunds"]
    assert len(refunds) == 1
    orders = (await client.get("/api/billing/orders", headers=member_headers)).json()["orders"]
    assert orders[0]["status"] == "partially_refunded"


async def test_provider_callback_no_auth_and_signature_checks(env) -> None:
    client, billing, provider = env
    billing_headers = await _member_token(client, billing, "bill2", "billing")
    created = await client.post(
        "/api/billing/orders",
        json={"amount_micros": 500_000, "method": "fake"},
        headers=billing_headers,
    )
    order = created.json()
    assert order["provider_order_id"].startswith("fake-")
    bad_body = json.dumps({"event_id": "evt-bad", "provider_order_id": order["provider_order_id"], "amount_micros": 500_000}).encode()
    bad = await client.post("/api/billing/payments/callback/fake", content=bad_body, headers={"x-fake-signature": "nope"})
    assert bad.status_code == 401 and "invalid_signature" in bad.json()["detail"]
    good_body = json.dumps({
        "event_id": "evt-good", "event_type": "paid", "amount_micros": 500_000,
        "provider_order_id": order["provider_order_id"], "external_txn_id": "txn-good",
    }).encode()
    good = await client.post(
        "/api/billing/payments/callback/fake",
        content=good_body,
        headers={"x-fake-signature": provider.sign(good_body)},
    )
    assert good.status_code == 200 and good.json()["duplicate"] is False
    duplicate = await client.post(
        "/api/billing/payments/callback/fake",
        content=good_body,
        headers={"x-fake-signature": provider.sign(good_body)},
    )
    assert duplicate.status_code == 200 and duplicate.json()["duplicate"] is True
    assert (await client.get("/api/billing/wallet", headers=billing_headers)).json()["balance_micros"] == 500_000
    unknown = await client.post("/api/billing/payments/callback/unknown", content=b"{}")
    assert unknown.status_code == 404


async def test_reconciliation_and_budget_routes(env) -> None:
    client, billing, _provider = env
    billing_headers = await _member_token(client, billing, "bill3", "billing")
    created = await client.post(
        "/api/billing/orders", json={"amount_micros": 2_000_000, "method": "manual"}, headers=billing_headers
    )
    order = created.json()
    await client.post(
        f"/api/billing/orders/{order['id']}/confirm",
        json={"external_txn_id": "txn-recon", "amount_micros": 2_000_000},
        headers=billing_headers,
    )
    exported = await client.get(
        "/api/billing/reconciliation/export",
        params={"period_start": "2026-01-01T00:00:00+00:00", "period_end": "2027-01-01T00:00:00+00:00"},
        headers=billing_headers,
    )
    assert exported.status_code == 200 and exported.text.startswith("\ufeff")
    reconciled = await client.post(
        "/api/billing/reconciliation",
        json={
            "channel": "manual",
            "rows": [{"transaction_id": "txn-recon", "amount_micros": 2_000_000}],
            "period_start": "2026-01-01T00:00:00+00:00",
            "period_end": "2027-01-01T00:00:00+00:00",
        },
        headers=billing_headers,
    )
    assert reconciled.status_code == 200 and reconciled.json()["differences"] == []
    budget = await client.put(
        "/api/billing/budget",
        json={"monthly_soft_micros": 100, "hard_limit_micros": 500, "low_balance_micros": 50, "channels": ["inbox"]},
        headers=billing_headers,
    )
    assert budget.status_code == 200 and budget.json()["hard_limit_micros"] == 500
    fetched = await client.get("/api/billing/budget", headers=billing_headers)
    assert fetched.status_code == 200 and fetched.json()["rule"]["hard_limit_micros"] == 500
    assert (await client.get("/api/billing/alerts", headers=billing_headers)).status_code == 200
