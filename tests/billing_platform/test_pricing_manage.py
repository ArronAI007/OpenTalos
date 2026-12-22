"""Sales price CRUD, validation and effective history (017 US3 T028/T031)."""

from __future__ import annotations

import pytest

from billing_platform.auth import BillingError


def test_price_versions_and_effective_times(service) -> None:
    first = service.pricing.set_price("m1", input_per_mtok_micros=100, effective_from="2026-01-01T00:00:00Z")
    second = service.pricing.set_price("m1", input_per_mtok_micros=200, effective_from="2026-06-01T00:00:00Z")
    assert first["id"] != second["id"]
    earlier = service.pricing.resolve("m1", at="2026-03-01T00:00:00Z")
    later = service.pricing.resolve("m1", at="2026-07-01T00:00:00Z")
    assert earlier["prices"]["input_per_mtok_micros"] == 100
    assert later["prices"]["input_per_mtok_micros"] == 200
    history = service.pricing.list_prices("m1")
    assert len(history) == 2


def test_price_validation_errors(service) -> None:
    for kwargs in (
        {"input_per_mtok_micros": -1},
        {"input_per_mtok_micros": 100, "explicit_free": True},
        {},
        {"markup_basis_points": -1},
    ):
        with pytest.raises(BillingError):
            service.pricing.set_price("bad", **kwargs)
    with pytest.raises(BillingError):
        service.pricing.set_price("bad", input_per_mtok_micros=1, effective_from="not-a-date")
