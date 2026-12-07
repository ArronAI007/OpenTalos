"""Session activity uses a 5-minute idle threshold (FR-018)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from gateway.request_log import GatewayRequestLog


def _session_row(row_id: str, when: datetime) -> dict:
    return {
        "id": row_id,
        "created_at": when.strftime("%Y-%m-%dT%H:%M:%S.%f"),
        "model_requested": "gpt-4o",
        "model_resolved": "gpt-4o",
        "provider": "openai",
        "account_name": "primary",
        "client_name": "Codex",
        "session_id": "session-1",
        "duration_ms": 1000,
        "input_tokens": 100,
        "output_tokens": 50,
        "cached_tokens": 0,
        "cache_write_tokens": 0,
        "cost_usd": 0.01,
    }


def test_active_seconds_count_only_gaps_within_five_minutes(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    log.import_session_usage(
        [
            _session_row("r1", datetime(2026, 12, 7, 0, 0, 0)),
            _session_row("r2", datetime(2026, 12, 7, 0, 3, 0)),
            _session_row("r3", datetime(2026, 12, 7, 0, 20, 0)),
        ]
    )

    active = log.session_usage_report()["session_active"]

    assert len(active) == 1
    assert active[0]["active_seconds"] == 180


def test_active_seconds_do_not_leak_across_agents(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    rows = [
        _session_row("r1", datetime(2026, 12, 7, 0, 0, 0)),
        {**_session_row("r2", datetime(2026, 12, 7, 0, 1, 0)), "client_name": "Claude Code"},
    ]
    log.import_session_usage(rows)

    active = {row["client_name"]: row["active_seconds"] for row in log.session_usage_report()["session_active"]}

    assert active == {"Codex": 0, "Claude Code": 0}


def test_session_hourly_tokens_include_cache(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    log.import_session_usage(
        [{**_session_row("r1", datetime(2026, 12, 7, 10, 0, 0)), "cached_tokens": 1000, "cache_write_tokens": 20}]
    )

    hourly = log.session_usage_report()["session_hourly"]

    assert hourly[0]["total_tokens"] == 1170
