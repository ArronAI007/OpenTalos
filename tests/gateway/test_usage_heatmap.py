"""Heatmap buckets stay on local dates (FR-014 exception, FR-020)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from gateway.request_log import GatewayRequestLog

from ledger_factory import record_fixed


def test_heatmap_bucket_uses_the_local_ledger_date(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    record_fixed(log, created_at=datetime(2026, 12, 7, 23, 30, 0))

    heatmap = log.usage_report()["heatmap"]

    assert [item["bucket"] for item in heatmap] == ["2026-12-07"]
    assert heatmap[0]["total_tokens"] == 1170


def test_heatmap_covers_a_53_week_window(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    now = datetime.now()
    record_fixed(log, created_at=now - timedelta(days=300))
    record_fixed(log, created_at=now - timedelta(days=400))

    heatmap = log.usage_report()["heatmap"]

    assert len(heatmap) == 1
