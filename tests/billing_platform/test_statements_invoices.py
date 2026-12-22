"""Billing periods, statements, differences, invoices and export (017 US4)."""

from __future__ import annotations

import datetime

import pytest

from billing_platform.auth import BillingError
from billing_platform.payments import ProviderRegistry
from billing_platform.service import BillingService


SNAPSHOT = {
    "priced": True, "source": "fixed", "explicit_free": False,
    "prices": {
        "input_per_mtok_micros": 1_000_000, "output_per_mtok_micros": 1_000_000,
        "cached_per_mtok_micros": 1_000_000, "reasoning_per_mtok_micros": 1_000_000,
    },
    "captured_at": "2026-12-22T00:00:00+00:00",
}


def _settled_charge(service, tenant_id, request_id, *, period_start="2026-12", amount_tokens=1000, reserve=5_000):
    service.wallet.deposit(
        tenant_id, amount_micros=100_000, ref_id=f"seed-{request_id}", note="seed",
    )
    charge = service.wallet.reserve(
        tenant_id=tenant_id, key_id="k1", model_requested="m", model_resolved="m",
        request_id=request_id, snapshot=SNAPSHOT, estimated_micros=reserve,
        reserved_micros=reserve, period_start=period_start,
    )
    return service.wallet.settle(
        charge["id"], input_tokens=amount_tokens, output_tokens=0, cached_tokens=0,
        reasoning_tokens=0, cost_micros=100,
    )


def test_close_period_is_snapshot_immutable_and_matches_ledger(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    _settled_charge(service, tenant_id, "req-a", amount_tokens=1000)
    _settled_charge(service, tenant_id, "req-b", amount_tokens=2000)
    result = service.invoices.close_period("2026-12")
    assert result["ok"] is True and result["duplicate"] is False
    statements = service.invoices.list_statements(tenant_id)
    assert len(statements) == 1
    statement = statements[0]
    assert statement["charge_total_micros"] == 3000
    assert statement["billable_micros"] == 3000
    assert statement["differences"] == []
    details = statement["details"]
    assert len(details["rows"]) == 2
    totals_by_model = {row["model"]: row["charge_micros"] for row in details["by_model"]}
    assert totals_by_model == {"m": 3000}
    assert details["by_key"][0]["key_id"] == "k1"
    # immutable snapshot: second close is idempotent and keeps totals
    again = service.invoices.close_period("2026-12")
    assert again["duplicate"] is True
    assert again["statements"][0]["charge_total_micros"] == 3000
    assert service.invoices.get_statement(tenant_id, statement["id"])["charge_total_micros"] == 3000
    # new charges in a new period do not change old statement
    _settled_charge(service, tenant_id, "req-c", period_start="2027-01", amount_tokens=500)
    assert service.invoices.get_statement(tenant_id, statement["id"])["charge_total_micros"] == 3000


def test_late_settlement_goes_to_next_period(service) -> None:
    service.invoices.ensure_period("2026-12")
    service.invoices.close_period("2026-12")
    moment = datetime.datetime(2026, 12, 20, tzinfo=datetime.timezone.utc)
    period_id, late = service.invoices.period_for_request(moment)
    assert period_id == "2027-01" and late is True


def test_billing_timezone_controls_period_boundaries(service) -> None:
    service.store.set_config("billing_timezone", "Asia/Shanghai")
    moment = datetime.datetime(2026, 12, 31, 23, 30, tzinfo=datetime.timezone.utc)
    assert service.invoices.current_period_id(moment) == "2027-01"
    service.store.set_config("billing_timezone", "UTC")
    assert service.invoices.current_period_id(moment) == "2026-12"


def test_injected_mismatch_produces_differences(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    with service.store.tx() as connection:
        connection.execute(
            "INSERT INTO billing_charges (id, request_id, tenant_id, period_start, price_snapshot,"
            " estimated_micros, reserved_micros, status, charge_micros, created_at, settled_at)"
            " VALUES ('fake-charge', 'fake-req', ?, '2026-11', ?, 500, 500, 'settled', 500, ?, ?)",
            (tenant_id, "{}", "2026-11-10T00:00:00+00:00", "2026-11-10T00:00:00+00:00"),
        )
    result = service.invoices.close_period("2026-11")
    statement = result["statements"][0]
    assert any(item["type"] == "charge_mismatch" for item in statement["differences"])


def test_invoice_amount_validation_status_flow_and_export(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    _settled_charge(service, tenant_id, "req-1", amount_tokens=1000)
    service.invoices.close_period("2026-12")
    statement = service.invoices.list_statements(tenant_id)[0]
    assert statement["billable_micros"] == 1000
    first = service.invoices.create_invoice_request(
        tenant_id, statement_id=statement["id"], amount_micros=600, note="first"
    )
    with pytest.raises(BillingError) as over:
        service.invoices.create_invoice_request(
            tenant_id, statement_id=statement["id"], amount_micros=500, note="too much"
        )
    assert over.value.code == "invoice_amount_exceeded"
    issued = service.invoices.update_invoice(
        tenant_id, first["id"], status="issued", operator_member_id="op"
    )
    assert issued["status"] == "issued" and issued["issued_at"]
    voided = service.invoices.update_invoice(
        tenant_id, first["id"], status="void", operator_member_id="op", void_reason="测试"
    )
    assert voided["status"] == "void" and voided["void_reason"] == "测试"
    with pytest.raises(BillingError) as bad_transition:
        service.invoices.update_invoice(tenant_id, first["id"], status="issued")
    assert bad_transition.value.status_code == 409
    # export CSV & markdown
    csv_content, csv_type = service.invoices.export_statement(tenant_id, statement["id"], "csv")
    assert csv_content.startswith("\ufeff") and "req-1" in csv_content and csv_type.startswith("text/csv")
    md_content, md_type = service.invoices.export_statement(tenant_id, statement["id"], "markdown")
    assert "Statement" in md_content and md_type.startswith("text/markdown")
    # cross-tenant isolation
    other = service.auth.create_tenant(name="Other")
    with pytest.raises(BillingError) as missing:
        service.invoices.get_statement(other["id"], statement["id"])
    assert missing.value.status_code == 404


def test_late_settlement_is_annotated_and_tenant_export_hides_cost_margin(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    service.pricing.set_price("m-late", input_per_mtok_micros=1_000_000, output_per_mtok_micros=1_000_000)
    service.invoices.close_period("2026-12")
    service.wallet.deposit(tenant_id, amount_micros=100_000, ref_id="late-seed")
    principal = service.auth.local_principal()
    reservation = service.precheck(
        principal,
        {"model": "m-late", "messages": [{"role": "user", "content": "hi"}]},
        "m-late",
        request_id="late-req-1",
    )
    assert reservation["late_period"] is True
    service.wallet.settle(
        reservation["charge_id"], input_tokens=100, output_tokens=100, cost_micros=50,
    )
    result = service.invoices.close_period(reservation["period_id"])
    statement = result["statements"][0]
    details = statement["details"]
    assert details["late_settlements"] and details["late_settlements"][0]["request_id"] == "late-req-1"
    assert details["notes"], "statement must annotate late settlements"
    # tenant-facing details/export never expose supplier cost or margin
    assert "cost_micros" not in details["rows"][0]
    assert "margin_micros" not in details["rows"][0]
    csv_content, _ = service.invoices.export_statement(tenant_id, statement["id"], "csv")
    assert "cost_micros" not in csv_content and "margin_micros" not in csv_content
    assert "late-req-1" in csv_content
    internal = service.invoices.internal_summary(tenant_id, statement["id"])
    assert internal["cost_total_micros"] == 50


def test_default_currency_follows_platform_setting(tmp_path) -> None:
    from billing_platform.service import BillingService
    from model_platform.control_plane import ControlPlaneStore

    db = tmp_path / "currency.db"
    control = ControlPlaneStore(db)
    control.set_price_currency("CNY")
    billing = BillingService(db, control_store=control)
    assert billing.store.default_tenant()["currency"] == "CNY"
    tenant = billing.auth.create_tenant(name="CN-Co")
    assert tenant["currency"] == "CNY"
    period = billing.invoices.ensure_period("2026-12")
    assert period["currency"] == "CNY"
