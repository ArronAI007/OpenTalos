"""Unused quota before reset alerts (Magpie-inspired, batch 1)."""

from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from gateway.request_log import GatewayRequestLog
from model_platform.control_plane import ControlPlaneStore
from model_platform.usage_alerts import check_usage_alerts


def test_reset_with_unused_quota_warns(tmp_path: Path) -> None:
    control = ControlPlaneStore(tmp_path / "chat.db")
    usage = GatewayRequestLog(control.path)
    account = control.create_account(
        provider="openai", name="main", backend="openai-compatible", api_key="sk-x"
    )
    control.update_alert_settings(enabled=True, reset_reminder=True, reset_hours=24)
    reset_at = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=2)).isoformat()
    control.record_quota_snapshot(
        account_id=account["id"], window_name="5h", remaining=90, limit_value=100,
        unit="req", reset_at=reset_at,
    )
    created = pytest.importorskip("asyncio").run(
        check_usage_alerts(control, usage)
    )
    messages = [item["message"] for item in created]
    assert any("仍有 90% 未使用" in message for message in messages)
    # Same window/day is deduped.
    again = pytest.importorskip("asyncio").run(check_usage_alerts(control, usage))
    assert not any("仍有 90% 未使用" in item["message"] for item in again)
