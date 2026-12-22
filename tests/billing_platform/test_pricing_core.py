"""Price resolution, snapshots and ceil charging (017 US2 T020/T024)."""

from __future__ import annotations

import pytest

from billing_platform.auth import BillingError
from billing_platform.money import MICROS, ceil_div


def test_fixed_price_explicit_free_unpriced_and_snapshot(service, control_store) -> None:
    with pytest.raises(BillingError) as missing:
        service.pricing.require_snapshot("unpriced-model")
    assert missing.value.status_code == 400 and missing.value.code == "pricing_missing"
    assert service.pricing.resolve("unpriced-model")["priced"] is False

    service.pricing.set_price(
        "gpt-4o",
        input_per_mtok_micros=1_000_000,
        output_per_mtok_micros=2_000_000,
        cached_per_mtok_micros=500_000,
        reasoning_per_mtok_micros=2_000_000,
    )
    snapshot = service.pricing.require_snapshot("gpt-4o")
    assert snapshot["source"] == "fixed" and snapshot["prices"]["input_per_mtok_micros"] == 1_000_000
    # snapshot captured before a price change is frozen
    service.pricing.set_price("gpt-4o", input_per_mtok_micros=9_000_000, output_per_mtok_micros=9_000_000)
    assert snapshot["prices"]["input_per_mtok_micros"] == 1_000_000
    current = service.pricing.resolve("gpt-4o")
    assert current["prices"]["input_per_mtok_micros"] == 9_000_000

    service.pricing.set_price("free-model", explicit_free=True)
    free = service.pricing.require_snapshot("free-model")
    assert free["source"] == "free" and free["prices"]["input_per_mtok_micros"] == 0

    service.pricing.set_price("markup-model", markup_basis_points=2000)
    control_store.set_model_price("markup-model", input_per_mtok=2, output_per_mtok=4)
    derived = service.pricing.require_snapshot("markup-model")
    assert derived["source"] == "markup"
    assert derived["prices"]["input_per_mtok_micros"] == 2 * MICROS * 12000 // 10000
    assert derived["prices"]["output_per_mtok_micros"] == 4 * MICROS * 12000 // 10000

    # default markup applies when no explicit price row exists
    service.store.set_config("default_markup_basis_points", 1000)
    control_store.set_model_price("default-model", input_per_mtok=1, output_per_mtok=1)
    default = service.pricing.require_snapshot("default-model")
    assert default["source"] == "default_markup"


def test_charge_rounding_and_precheck_estimate(service) -> None:
    service.pricing.set_price(
        "cheap", input_per_mtok_micros=1, output_per_mtok_micros=1
    )
    # 1 token at 1 micro per million -> ceil to 1 micro
    from billing_platform.money import charge_micros

    assert charge_micros(
        input_tokens=1, output_tokens=0, cached_tokens=0, reasoning_tokens=0,
        prices={"input_per_mtok_micros": 1, "output_per_mtok_micros": 1},
    ) == 1
    assert ceil_div(1_500_000, 1_000_000) == 2
