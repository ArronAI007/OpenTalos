"""Focused refunds & reconciliation wrappers (017 US5 T044/T048/T049)."""

from __future__ import annotations

from billing_platform.service import BillingService


def test_reconcile_clean_period_has_no_differences(db_path, control_store) -> None:
    service = BillingService(db_path, control_store=control_store)
    tenant_id = service.store.default_tenant()["id"]
    order = service.payments.create_order(tenant_id, amount_micros=4000, method="manual")
    service.payments.confirm_order(tenant_id, order["id"], external_txn_id="txn-clean")
    result = service.payments.reconcile(
        tenant_id,
        channel="manual",
        rows=[{"transaction_id": "txn-clean", "amount_micros": 4000}],
        period_start="2026-01-01T00:00:00+00:00",
        period_end="2027-01-01T00:00:00+00:00",
    )
    assert result["differences"] == []
    assert result["channel_summary"]["total_micros"] == 4000
