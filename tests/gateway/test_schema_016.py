"""Schema migrations for request log, health table and control plane (016 T006)."""

from __future__ import annotations

from pathlib import Path

from gateway.request_log import GatewayRequestLog
from model_platform.control_plane import ControlPlaneStore


def test_gateway_requests_new_columns_and_health_table(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    started = log.start(
        model_requested="m", stream=False, client="test", request_id="req-1"
    )
    assert started["id"] == "req-1"
    log.finish(
        "req-1",
        status="error",
        failure_class="upstream_timeout",
        warnings=[{"code": "reasoning_suppressed", "detail": "d"}],
        excluded=[{"model": "m", "reason": "cooldown"}],
    )
    row = log.get("req-1")
    assert row["failure_class"] == "upstream_timeout"
    assert "reasoning_suppressed" in row["warnings"]
    assert "cooldown" in row["excluded"]
    with log._connect() as connection:
        tables = {
            r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert "gateway_candidate_health" in tables


def test_control_plane_new_columns_and_group_preference(tmp_path: Path) -> None:
    store = ControlPlaneStore(tmp_path / "chat.db")
    with store._connect() as connection:
        model_cols = {r["name"] for r in connection.execute("PRAGMA table_info(control_models)")}
        group_cols = {r["name"] for r in connection.execute("PRAGMA table_info(routing_groups)")}
    assert "supports_vision" in model_cols
    assert "preference" in group_cols
    group = store.create_routing_group(
        name="g", mode="order", members=[{"target": "openai/A/gpt-4o"}], preference="cheapest"
    )
    assert group["preference"] == "cheapest"
    updated = store.update_routing_group("g", preference="fastest")
    assert updated["preference"] == "fastest"
    import pytest
    from model_platform.control_plane import ControlPlaneValidationError
    with pytest.raises(ControlPlaneValidationError):
        store.create_routing_group(name="bad", mode="order", members=[], preference="bogus")
