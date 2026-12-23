"""Embedding invoice detail by_model aggregation tests (021 T024)."""

from __future__ import annotations

from pathlib import Path

from billing_platform.service import BillingService


def test_invoice_details_by_model_includes_requests_tokens_and_amount(tmp_path: Path) -> None:
    billing = BillingService(tmp_path / "billing.db")
    tenant = billing.store.default_tenant()
    billing.wallet.adjust(tenant["id"], amount_micros=1_000_000, direction="credit",
                          reason="seed", idempotency="seed")
    billing.pricing.set_price("emb-model", input_per_mtok_micros=1_000_000,
                              output_per_mtok_micros=1_000_000)
    principal = billing.auth.local_principal()
    for rid in ("e1", "e2"):
        reservation = billing.precheck(
            principal, {"model": "emb-model", "input": "hi"}, "emb-model",
            request_id=rid, embedding=True,
        )
        billing.settle(reservation["charge_id"],
                       {"prompt_tokens": 3, "completion_tokens": 0, "total_tokens": 3},
                       cost_usd=0.000003)
    period_id, _late = billing.invoices.period_for_request()
    closed = billing.invoices.close_period(period_id)
    statement = closed["statements"][0]
    details = statement["details"]
    assert details["by_model"] == [{
        "model": "emb-model", "requests": 2, "input_tokens": 6,
        "output_tokens": 0, "charge_micros": 6,
    }]
    assert details["rows"][0]["input_tokens"] == 3
    assert details["rows"][0]["output_tokens"] == 0
    assert details["rows"][0]["charge_micros"] == 3
    csv_text, _mime = billing.invoices.export_statement(tenant["id"], statement["id"], "csv")
    assert "input_tokens" in csv_text and "emb-model" in csv_text
    md_text, _mime2 = billing.invoices.export_statement(tenant["id"], statement["id"], "markdown")
    assert "emb-model" in md_text
