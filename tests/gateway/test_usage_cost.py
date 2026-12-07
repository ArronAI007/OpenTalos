"""Repricing contract: unpriced is reversible and never touches tokens (FR-010..013)."""

from __future__ import annotations

from pathlib import Path

import pytest

from gateway.request_log import GatewayRequestLog

from ledger_factory import record_fixed


def test_reprice_clears_cost_when_price_is_gone(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    row = record_fixed(log, cost_usd=0.5)
    before = log.get(row["id"])

    log.reprice_usage({}, "USD", force=True)

    after = log.get(row["id"])
    assert after["cost_usd"] is None
    assert after["unpriced"] is True
    assert after["total_tokens"] == before["total_tokens"]


def test_reprice_uses_custom_price_and_keeps_tokens(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    row = record_fixed(log, cost_usd=None, input_tokens=1_000_000, output_tokens=0)

    log.reprice_usage(
        {"gpt-4o": {"input_per_mtok": 2.0, "output_per_mtok": 10.0}},
        "USD",
        force=True,
    )

    after = log.get(row["id"])
    # 1M input at $2/Mtok + cached/cache_write at the input rate.
    assert after["cost_usd"] == pytest.approx(2.00204)
    assert after["unpriced"] is False
    assert after["input_tokens"] == 1_000_000


def test_reprice_never_charges_rejected_rows(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    row = record_fixed(log, billable=0, cost_usd=0.9)

    log.reprice_usage(
        {"gpt-4o": {"input_per_mtok": 2.0, "output_per_mtok": 10.0}},
        "USD",
        force=True,
    )

    after = log.get(row["id"])
    assert after["cost_usd"] is None
    assert after["unpriced"] is False  # rejected, not "unpriced"
