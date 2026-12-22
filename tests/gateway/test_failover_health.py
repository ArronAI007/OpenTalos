"""Candidate health state machine and cooldown settings (016 US4 T029)."""

from __future__ import annotations

import datetime
from pathlib import Path

from gateway.request_log import GatewayRequestLog
from model_platform.control_plane import ControlPlaneStore


def test_candidate_health_threshold_cooldown_and_expiry(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    now = datetime.datetime(2026, 12, 22, 10, 0, tzinfo=datetime.UTC)
    for _ in range(2):
        state = log.record_candidate_failure(
            "acc", "model", threshold=3, cooldown_seconds=60, now=now
        )
        assert state["cooldown_until"] is None
    state = log.record_candidate_failure("acc", "model", threshold=3, cooldown_seconds=60, now=now)
    assert state["consecutive_failures"] == 3
    assert state["cooldown_until"] is not None
    assert log.get_candidate_health("acc", "model", now)["in_cooldown"] is True
    later = now + datetime.timedelta(seconds=61)
    assert log.get_candidate_health("acc", "model", later)["in_cooldown"] is False
    log.record_candidate_success("acc", "model")
    state = log.get_candidate_health("acc", "model", later)
    assert state["consecutive_failures"] == 0
    assert state["cooldown_until"] is None


def test_candidate_failure_rows_are_persisted(tmp_path: Path) -> None:
    path = tmp_path / "gateway.db"
    first = GatewayRequestLog(path)
    first.record_candidate_failure("acc", "model", threshold=3, cooldown_seconds=60)
    reopened = GatewayRequestLog(path)
    assert reopened.get_candidate_health("acc", "model")["consecutive_failures"] == 1
    assert reopened.list_candidate_health()[0]["account_id"] == "acc"
