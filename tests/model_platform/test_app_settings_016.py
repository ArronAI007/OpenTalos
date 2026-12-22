"""Gateway/supervisor settings keys (016 T004)."""

from __future__ import annotations

from pathlib import Path

import pytest

from model_platform.app_settings import (
    EXPORT_KEYS,
    GROUPS,
    SETTINGS_SPEC,
    AppSettingsStore,
)
from model_platform.control_plane import ControlPlaneStore, ControlPlaneValidationError


EXPECTED = {
    "gateway_max_failover_attempts": (3, 1, 10),
    "gateway_candidate_failure_threshold": (3, 1, 20),
    "gateway_candidate_cooldown_seconds": (60, 1, 3600),
    "desktop_restart_limit": (3, 1, 10),
    "desktop_restart_window_seconds": (300, 30, 3600),
}


def test_defaults_groups_and_export(tmp_path: Path) -> None:
    store = ControlPlaneStore(tmp_path / "chat.db")
    settings = AppSettingsStore(store).get()
    for key, (default, _, _) in EXPECTED.items():
        assert key in SETTINGS_SPEC
        assert settings[key] == default
        assert key in EXPORT_KEYS
    assert "gateway_max_failover_attempts" in GROUPS["gateway"]
    assert "desktop_restart_limit" in GROUPS["lifecycle"]
    assert "desktop_restart_window_seconds" in GROUPS["lifecycle"]


@pytest.mark.parametrize("key,value", [
    ("gateway_max_failover_attempts", 0),
    ("gateway_max_failover_attempts", 11),
    ("gateway_candidate_failure_threshold", 0),
    ("gateway_candidate_cooldown_seconds", 0),
    ("desktop_restart_limit", 11),
    ("desktop_restart_window_seconds", 10),
])
def test_out_of_range_values_rejected(tmp_path: Path, key: str, value: int) -> None:
    store = ControlPlaneStore(tmp_path / "chat.db")
    with pytest.raises(ControlPlaneValidationError):
        AppSettingsStore(store).update({key: value})
