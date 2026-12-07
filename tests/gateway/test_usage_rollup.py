"""Rollup parity: aggregated reports must equal the row-by-row ones (014)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from gateway.request_log import GatewayRequestLog

from ledger_factory import record, record_fixed

TODAY = datetime(2026, 12, 7, 9, 0, 0)


def _session_row(row_id: str, when: datetime, *, client: str = "Codex", session: str = "s-1") -> dict:
    return {
        "id": row_id,
        "created_at": when.strftime("%Y-%m-%dT%H:%M:%S.%f"),
        "model_requested": "gpt-4o",
        "model_resolved": "gpt-4o",
        "provider": "openai",
        "account_name": client,
        "client_name": client,
        "session_id": session,
        "duration_ms": 1000,
        "input_tokens": 100,
        "output_tokens": 50,
        "cached_tokens": 1000,
        "cache_write_tokens": 20,
        "cost_usd": 0.01,
    }


def _seed(log: GatewayRequestLog) -> None:
    record_fixed(log, created_at=TODAY, client_name="Codex", model="gpt-4o")
    record_fixed(
        log,
        created_at=TODAY + timedelta(minutes=5),
        status="error",
        billable=0,
        cost_usd=None,
        client_name="Claude Code",
        model="claude-sonnet-5",
    )
    parent = record_fixed(log, created_at=TODAY + timedelta(minutes=10), client_name="Codex")
    record(
        log,
        created_at=TODAY + timedelta(minutes=11),
        parent_request_id=parent["id"],
        attempt=2,
        status="error",
        billable=0,
        cost_usd=None,
    )
    log.import_session_usage(
        [
            _session_row("s1", TODAY + timedelta(hours=1)),
            _session_row("s2", TODAY + timedelta(hours=1, minutes=3)),
            _session_row("s3", TODAY + timedelta(hours=2, minutes=10)),
        ]
    )


def _sorted(rows: list[dict], keys: tuple[str, ...]) -> list[dict]:
    return sorted(rows, key=lambda row: tuple(str(row.get(key) or "") for key in keys))


def _assert_report_equal(aggregated: dict, raw: dict) -> None:
    assert aggregated["summary"] == raw["summary"]
    assert aggregated["filters"] == raw["filters"]
    assert _sorted(aggregated["hourly"], ("bucket",)) == _sorted(raw["hourly"], ("bucket",))
    assert _sorted(aggregated["daily"], ("bucket",)) == _sorted(raw["daily"], ("bucket",))
    assert _sorted(aggregated["heatmap"], ("bucket",)) == _sorted(raw["heatmap"], ("bucket",))
    assert _sorted(aggregated["hourly_series"], ("bucket", "model_resolved", "provider", "client_name")) == _sorted(
        raw["hourly_series"], ("bucket", "model_resolved", "provider", "client_name")
    )
    assert _sorted(aggregated["daily_series"], ("bucket", "model_resolved", "provider", "client_name")) == _sorted(
        raw["daily_series"], ("bucket", "model_resolved", "provider", "client_name")
    )
    assert _sorted(aggregated["breakdown"], ("model_resolved", "provider", "account_name", "client_name")) == _sorted(
        raw["breakdown"], ("model_resolved", "provider", "account_name", "client_name")
    )


@pytest.fixture
def log(tmp_path: Path) -> GatewayRequestLog:
    instance = GatewayRequestLog(tmp_path / "gateway.db")
    _seed(instance)
    return instance


def test_rollup_report_matches_raw_without_filters(log: GatewayRequestLog) -> None:
    _assert_report_equal(log.usage_report(), log._usage_report_raw())


@pytest.mark.parametrize(
    "kwargs",
    [
        {"status": "failed"},
        {"agent": "Codex"},
        {"model": "gpt-4o"},
        {"start": "2026-12-07T00:00:00", "end": "2026-12-07T23:59:59"},
        {"start": "2026-12-07T09:30:00", "end": "2026-12-07T23:59:59"},
    ],
)
def test_rollup_report_matches_raw_with_filters(log: GatewayRequestLog, kwargs: dict) -> None:
    _assert_report_equal(log.usage_report(**kwargs), log._usage_report_raw(**kwargs))


def test_search_falls_back_to_raw(log: GatewayRequestLog) -> None:
    assert log.usage_report(search="claude-sonnet") == log._usage_report_raw(search="claude-sonnet")


def test_incremental_refresh_picks_up_new_rows(log: GatewayRequestLog) -> None:
    log.ensure_rollups()
    record_fixed(log, created_at=TODAY + timedelta(minutes=30), client_name="Pi", model="gpt-4o")

    _assert_report_equal(log.usage_report(), log._usage_report_raw())


def test_session_rollup_matches_raw(log: GatewayRequestLog) -> None:
    aggregated = log.session_usage_report()
    raw = log._session_usage_report_raw()

    assert _sorted(aggregated["session_rows"], ("session_id", "model_resolved")) == _sorted(
        raw["session_rows"], ("session_id", "model_resolved")
    )
    assert _sorted(aggregated["session_daily"], ("session_id", "day")) == _sorted(
        raw["session_daily"], ("session_id", "day")
    )
    assert _sorted(aggregated["session_hourly"], ("session_id", "weekday", "hour")) == _sorted(
        raw["session_hourly"], ("session_id", "weekday", "hour")
    )
    assert _sorted(aggregated["session_active"], ("session_id",)) == _sorted(
        raw["session_active"], ("session_id",)
    )


def test_cross_hour_active_seconds_are_counted(log: GatewayRequestLog) -> None:
    # 09:58 and 10:01: three minutes apart across an hour boundary.
    log.import_session_usage(
        [
            _session_row("c1", datetime(2026, 12, 7, 9, 58, 0), session="s-cross"),
            _session_row("c2", datetime(2026, 12, 7, 10, 1, 0), session="s-cross"),
        ]
    )

    active = {
        row["session_id"]: row["active_seconds"]
        for row in log.session_usage_report()["session_active"]
    }

    assert active["s-cross"] == pytest.approx(180, abs=0.01)


def test_reprice_invalidates_the_rollup(log: GatewayRequestLog) -> None:
    log.ensure_rollups()
    log.reprice_usage({"gpt-4o": {"input_per_mtok": 2.0, "output_per_mtok": 10.0}}, "USD", force=True)

    _assert_report_equal(log.usage_report(), log._usage_report_raw())


def test_rollup_self_heals_when_state_is_lost(log: GatewayRequestLog) -> None:
    log.ensure_rollups()
    with log._connect() as connection:
        connection.execute("DELETE FROM usage_rollup_state")
        connection.execute("DELETE FROM usage_hourly")
        connection.execute("DELETE FROM usage_session_hourly")
        connection.execute("DELETE FROM usage_session_model_daily")

    _assert_report_equal(log.usage_report(), log._usage_report_raw())
    assert log.session_usage_report()["session_rows"]


def test_empty_ledger_is_safe(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "empty.db")

    report = log.usage_report()

    assert report["summary"]["requests"] == 0
    assert report["hourly"] == []
    assert log.session_usage_report()["session_rows"] == []


def test_summary_matches_raw(log: GatewayRequestLog) -> None:
    assert log.usage_summary() == log._usage_summary_raw()


def test_summary_sees_new_rows_after_refresh(log: GatewayRequestLog) -> None:
    log.usage_summary()
    record_fixed(log, created_at=TODAY + timedelta(minutes=45), client_name="Pi")

    assert log.usage_summary() == log._usage_summary_raw()


def test_session_unpriced_requests_survive_the_rollup(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    log.import_session_usage(
        [
            {
                **_session_row("u1", TODAY + timedelta(hours=1)),
                "model_resolved": "hy4-flash-free",
                "cost_usd": None,
            }
        ]
    )

    rollup = log.session_usage_report()
    raw = log._session_usage_report_raw()

    assert rollup["session_rows"] == raw["session_rows"]
    assert sum(row["unpriced_requests"] for row in rollup["session_rows"]) == 1
