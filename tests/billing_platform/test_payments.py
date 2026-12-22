"""Payment orders, callbacks, refunds and idempotency (017 US5 T042/T046/T047)."""

from __future__ import annotations

import datetime
import json

import pytest

from billing_platform.auth import BillingError
from billing_platform.payments import PaymentService, ProviderRegistry, ProviderEvent
from billing_platform.service import BillingService
from billing_platform.store import BillingStore
from gateway_access.store import GatewayAccessStore


def _sign_payload(provider, payload: dict) -> tuple[dict, bytes]:
    body = json.dumps(payload).encode()
    return {"x-fake-signature": provider.sign(body)}, body


def test_manual_order_confirm_idempotent_and_expiry(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    order = service.payments.create_order(tenant_id, amount_micros=1_000_000, method="manual", note="bank")
    assert order["status"] == "pending" and order["currency"] == "USD"
    with pytest.raises(BillingError) as mismatch:
        service.payments.confirm_order(
            tenant_id, order["id"], external_txn_id="txn-1", amount_micros=900_000
        )
    assert mismatch.value.code == "order_amount_mismatch"
    confirmed = service.payments.confirm_order(
        tenant_id, order["id"], external_txn_id="txn-1", amount_micros=1_000_000
    )
    assert confirmed["order"]["status"] == "paid"
    assert service.wallet.get_wallet(tenant_id)["balance_micros"] == 1_000_000
    duplicate = service.payments.confirm_order(
        tenant_id, order["id"], external_txn_id="txn-1", amount_micros=1_000_000
    )
    assert duplicate["duplicate"] is True
    assert service.wallet.get_wallet(tenant_id)["balance_micros"] == 1_000_000
    with pytest.raises(BillingError) as conflict:
        service.payments.confirm_order(tenant_id, order["id"], external_txn_id="txn-2")
    assert conflict.value.status_code == 409
    # expired order cannot be confirmed
    expired = service.payments.create_order(tenant_id, amount_micros=500_000, method="manual")
    with service.store.tx() as connection:
        past = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=5)).isoformat()
        connection.execute("UPDATE payment_orders SET expires_at = ? WHERE id = ?", (past, expired["id"]))
    orders = {o["id"]: o for o in service.payments.list_orders(tenant_id)}
    assert orders[expired["id"]]["status"] == "expired"
    with pytest.raises(BillingError) as expired_error:
        service.payments.confirm_order(tenant_id, expired["id"], external_txn_id="txn-late")
    assert expired_error.value.status_code == 409


def test_provider_callback_signature_idempotency_mismatch_and_late(db_path, control_store, fake_provider) -> None:
    registry = ProviderRegistry()
    registry.register(fake_provider)
    service = BillingService(db_path, control_store=control_store, providers=registry)
    tenant_id = service.store.default_tenant()["id"]
    order = service.payments.create_order(tenant_id, amount_micros=2_000_000, method="fake")
    provider_order_id = order["provider_order_id"]
    # invalid signature -> 401, no credit
    with pytest.raises(BillingError) as bad_sig:
        service.payments.handle_callback("fake", {"x-fake-signature": "nope"}, b"{}")
    assert bad_sig.value.status_code == 401 and bad_sig.value.code == "invalid_signature"
    assert service.wallet.get_wallet(tenant_id)["balance_micros"] == 0
    # amount mismatch -> 400, no credit
    headers, body = _sign_payload(fake_provider, {
        "event_id": "evt-1", "event_type": "paid", "amount_micros": 1_000_000,
        "provider_order_id": provider_order_id, "external_txn_id": "txn-1",
    })
    with pytest.raises(BillingError) as mismatch:
        service.payments.handle_callback("fake", headers, body)
    assert mismatch.value.code == "amount_mismatch"
    assert service.wallet.get_wallet(tenant_id)["balance_micros"] == 0
    # valid callback credits once; duplicate event id is idempotent
    headers, body = _sign_payload(fake_provider, {
        "event_id": "evt-2", "event_type": "paid", "amount_micros": 2_000_000,
        "provider_order_id": provider_order_id, "external_txn_id": "txn-1",
    })
    first = service.payments.handle_callback("fake", headers, body)
    assert first["duplicate"] is False
    assert service.wallet.get_wallet(tenant_id)["balance_micros"] == 2_000_000
    duplicate = service.payments.handle_callback("fake", headers, body)
    assert duplicate["duplicate"] is True
    assert service.wallet.get_wallet(tenant_id)["balance_micros"] == 2_000_000
    # expired order paid callback becomes late_paid without credit
    order2 = service.payments.create_order(tenant_id, amount_micros=3_000_000, method="fake")
    with service.store.tx() as connection:
        past = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=5)).isoformat()
        connection.execute("UPDATE payment_orders SET expires_at = ? WHERE id = ?", (past, order2["id"]))
    with service.store.tx() as connection:
        connection.execute("UPDATE payment_orders SET status = 'expired' WHERE id = ?", (order2["id"],))
    headers, body = _sign_payload(fake_provider, {
        "event_id": "evt-3", "event_type": "paid", "amount_micros": 3_000_000,
        "provider_order_id": order2["provider_order_id"], "external_txn_id": "txn-late",
    })
    late = service.payments.handle_callback("fake", headers, body)
    assert late["status"] == "late_paid"
    assert service.wallet.get_wallet(tenant_id)["balance_micros"] == 2_000_000
    with service.store._connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM alert_events WHERE tenant_id = ? AND rule_kind = 'late_payment'", (tenant_id,)
        ).fetchone()[0] == 1
    # unknown provider
    with pytest.raises(BillingError) as unknown:
        service.payments.handle_callback("nope", {}, b"{}")
    assert unknown.value.status_code == 404
    # manual provider rejects online callback
    with pytest.raises(BillingError) as manual_cb:
        service.payments.handle_callback("manual", {}, b"{}")
    assert manual_cb.value.status_code == 400


def test_refunds_partial_full_over_and_debt_repayment(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    order = service.payments.create_order(tenant_id, amount_micros=1_000_000, method="manual")
    service.payments.confirm_order(tenant_id, order["id"], external_txn_id="txn-r")
    partial = service.payments.refund_order(tenant_id, order["id"], amount_micros=300_000, reason="partial")
    assert partial["refund"]["status"] == "completed"
    assert service.payments.get_order(tenant_id, order["id"])["status"] == "partially_refunded"
    assert service.wallet.get_wallet(tenant_id)["balance_micros"] == 700_000
    with pytest.raises(BillingError) as over:
        service.payments.refund_order(tenant_id, order["id"], amount_micros=800_000)
    assert over.value.code == "refund_exceeds_order"
    rest = service.payments.refund_order(tenant_id, order["id"], amount_micros=700_000)
    assert rest["wallet"]["deducted_micros"] == 700_000
    assert service.payments.get_order(tenant_id, order["id"])["status"] == "refunded"
    assert service.wallet.get_wallet(tenant_id)["balance_micros"] == 0
    # refund on a fresh paid order after balance is spent -> debt
    order2 = service.payments.create_order(tenant_id, amount_micros=500_000, method="manual")
    service.payments.confirm_order(tenant_id, order2["id"], external_txn_id="txn-r2")
    service.wallet.adjust(tenant_id, amount_micros=500_000, direction="debit", reason="spend", idempotency="spend-1")
    refund = service.payments.refund_order(tenant_id, order2["id"], amount_micros=500_000, reason="unused")
    assert refund["wallet"]["deducted_micros"] == 0 and refund["wallet"]["debt_added_micros"] == 500_000
    assert service.wallet.get_wallet(tenant_id)["debt_micros"] == 500_000
    # refunds listing and ledger verification
    assert len(service.payments.list_refunds(tenant_id)) == 3
    assert service.wallet.verify_ledger(tenant_id)["ok"] is True


def test_reconciliation_export_and_differences(db_path, control_store) -> None:
    service = BillingService(db_path, control_store=control_store)
    tenant_id = service.store.default_tenant()["id"]
    o1 = service.payments.create_order(tenant_id, amount_micros=1000, method="manual")
    service.payments.confirm_order(tenant_id, o1["id"], external_txn_id="txn-1")
    o2 = service.payments.create_order(tenant_id, amount_micros=2000, method="manual")
    service.payments.confirm_order(tenant_id, o2["id"], external_txn_id="txn-2")
    csv_content, _ = service.payments.export_reconciliation(
        tenant_id, period_start="2026-01-01T00:00:00+00:00", period_end="2027-01-01T00:00:00+00:00"
    )
    assert "\ufeff" in csv_content and "order" in csv_content and "wallet_summary" in csv_content
    result = service.payments.reconcile(
        tenant_id,
        channel="manual",
        rows=[
            {"transaction_id": "txn-1", "amount_micros": 999},     # amount mismatch
            {"transaction_id": "txn-x", "amount_micros": 500},     # missing in platform
        ],
        period_start="2026-01-01T00:00:00+00:00",
        period_end="2027-01-01T00:00:00+00:00",
    )
    types = {item["type"] for item in result["differences"]}
    assert {"amount_mismatch", "missing_in_platform", "missing_in_channel"} <= types
    assert result["platform_summary"]["count"] == 2
