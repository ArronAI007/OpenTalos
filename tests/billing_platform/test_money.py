"""Micros money math and idempotency helpers (017 T006/T007)."""

from __future__ import annotations

import pytest

from billing_platform.money import (
    MICROS, ceil_div, charge_micros, estimate_charge_micros, idempotency_key, usd_to_micros,
)


def test_integer_micros_math_and_rounding() -> None:
    assert MICROS == 1_000_000
    assert ceil_div(1, 3) == 1
    assert ceil_div(0, 5) == 0
    assert ceil_div(-1, 3) == 0
    with pytest.raises(ValueError):
        ceil_div(1, 0)
    prices = {
        "input_per_mtok_micros": 3_000_000,
        "output_per_mtok_micros": 9_000_000,
        "cached_per_mtok_micros": 300_000,
        "reasoning_per_mtok_micros": 9_000_000,
    }
    # 100 regular input + 50 cached + 40 regular output + 10 reasoning
    expected = ceil_div(
        100 * 3_000_000 + 50 * 300_000 + 40 * 9_000_000 + 10 * 9_000_000, MICROS
    )
    assert charge_micros(
        input_tokens=150, output_tokens=50, cached_tokens=50, reasoning_tokens=10, prices=prices
    ) == expected
    # non-zero usage with free price -> 0; non-zero usage with tiny price -> at least 1 micro
    assert charge_micros(input_tokens=100, output_tokens=0, cached_tokens=0, reasoning_tokens=0,
                         prices={"input_per_mtok_micros": 0, "output_per_mtok_micros": 0}) == 0
    assert charge_micros(input_tokens=1, output_tokens=0, cached_tokens=0, reasoning_tokens=0,
                         prices={"input_per_mtok_micros": 1}) == 1
    assert usd_to_micros(1.5) == 1_500_000
    assert usd_to_micros(None) == 0


def test_estimate_ceiling_and_idempotency_key() -> None:
    prices = {"input_per_mtok_micros": 3_000_000, "output_per_mtok_micros": 9_000_000}
    estimate = estimate_charge_micros(
        estimated_input_tokens=1000, max_tokens=500, prices=prices, safety_basis_points=12000
    )
    base = ceil_div(1000 * 3_000_000 + 500 * 9_000_000, MICROS)
    assert estimate == ceil_div(base * 12000 // 10000, 1)
    assert idempotency_key("settle", "req-1") == idempotency_key("settle", "req-1")
    assert idempotency_key("settle", "req-1") != idempotency_key("reserve", "req-1")
