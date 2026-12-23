"""Embedding billing precheck/settle/release tests (021 T023)."""

from __future__ import annotations

from pathlib import Path

import pytest
from billing_platform.auth import BillingError
from billing_platform.service import BillingService
from model_platform.control_plane import ControlPlaneStore


def _service(tmp_path: Path, *, price=True, fund=1_000_000):
    control = ControlPlaneStore(tmp_path / "control.db")
    billing = BillingService(tmp_path / "billing.db", control_store=control)
    tenant = billing.store.default_tenant()
    if fund:
        billing.wallet.adjust(tenant["id"], amount_micros=fund, direction="credit",
                              reason="seed", idempotency="seed")
    if price:
        billing.pricing.set_price("emb-model", input_per_mtok_micros=1_000_000,
                                  output_per_mtok_micros=1_000_000)
    return billing, tenant, billing.auth.local_principal()


def test_embedding_precheck_output_zero_and_utf8_estimate(tmp_path: Path) -> None:
    billing, tenant, principal = _service(tmp_path)
    reservation = billing.precheck(
        principal, {"model": "emb-model", "input": ["a中b"]}, "emb-model",
        request_id="req-e1", embedding=True,
    )
    assert reservation["estimated_micros"] > 0
    settled = billing.settle(
        reservation["charge_id"],
        {"prompt_tokens": 2, "completion_tokens": 0, "total_tokens": 2},
        cost_usd=0.000002,
    )
    assert settled["status"] == "settled"
    assert settled["input_tokens"] == 2 and settled["output_tokens"] == 0
    assert settled["charge_micros"] == 2
    wallet = billing.wallet.get_wallet(tenant["id"])
    assert wallet["balance_micros"] == 1_000_000 - 2 and wallet["frozen_micros"] == 0
    # release path leaves no freeze/charge
    second = billing.precheck(
        principal, {"model": "emb-model", "input": "hi"}, "emb-model",
        request_id="req-e2", embedding=True,
    )
    released = billing.release(second["charge_id"])
    assert released["status"] == "released"
    assert billing.wallet.get_wallet(tenant["id"])["frozen_micros"] == 0


def test_embedding_precheck_rejects_unpriced_and_insufficient(tmp_path: Path) -> None:
    billing, _tenant, principal = _service(tmp_path, price=False)
    with pytest.raises(BillingError) as missing:
        billing.precheck(principal, {"model": "emb-model", "input": "hi"}, "emb-model",
                         request_id="r1", embedding=True)
    assert missing.value.code == "pricing_missing" and missing.value.status_code == 400
    billing2, _t2, principal2 = _service(tmp_path / "poor", fund=0)
    with pytest.raises(BillingError) as poor:
        billing2.precheck(principal2, {"model": "emb-model", "input": "hi"}, "emb-model",
                          request_id="r2", embedding=True)
    assert poor.value.code == "insufficient_balance" and poor.value.status_code == 402
    # explicit free price
    billing2.pricing.set_price("emb-model", explicit_free=True)
    free = billing2.precheck(principal2, {"model": "emb-model", "input": "hi"}, "emb-model",
                             request_id="r3", embedding=True)
    assert free["reserved_micros"] == 0
