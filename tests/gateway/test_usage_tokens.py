"""Token contract: one formula everywhere (010 FR-001..FR-005)."""

from __future__ import annotations

from pathlib import Path

import pytest

from gateway.request_log import GatewayRequestLog

from ledger_factory import FIXED_TOTAL, record, record_fixed


def _log(tmp_path: Path) -> GatewayRequestLog:
    return GatewayRequestLog(tmp_path / "gateway.db")


def test_fixed_sample_totals_and_cache_hit_rate(tmp_path: Path) -> None:
    log = _log(tmp_path)
    record_fixed(log)

    row = log.query_requests()["requests"][0]
    report = log.usage_report()["summary"]
    csv_line = log.export_csv().strip().splitlines()[1].split(",")

    assert row["total_tokens"] == FIXED_TOTAL == 1170
    assert report["input_tokens"] == 100  # cache reads are never folded into input
    assert report["cached_tokens"] == 1000
    assert report["cache_write_tokens"] == 20
    assert report["total_tokens"] == FIXED_TOTAL
    assert report["cache_hit_rate"] == pytest.approx(1000 / 1100 * 100)
    assert csv_line[-8] == "1170"  # total_tokens column (4 embedding columns appended in 021)


def test_zero_cache_reads_report_zero_hit_rate(tmp_path: Path) -> None:
    log = _log(tmp_path)
    record(log, input_tokens=10, output_tokens=5)

    assert log.usage_report()["summary"]["cache_hit_rate"] == 0
    assert log.query_requests()["summary"]["cache_hit_rate"] == 0


def test_missing_tokens_are_absent_not_zero(tmp_path: Path) -> None:
    log = _log(tmp_path)
    record(log)

    row = log.query_requests()["requests"][0]

    # No usage recorded: every token field stays 0, but the row is flagged so
    # the UI can print "unknown" instead of a fake zero (FR-006).
    assert row["total_tokens"] == 0
    assert row["tokens_missing"] is True
