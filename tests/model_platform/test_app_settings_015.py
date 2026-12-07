"""015 settings table: new keys, validation and read-only fields (T005)."""

from __future__ import annotations

import json

import pytest

from model_platform.app_settings import DEFAULT_SETTINGS, GROUPS, SETTINGS_SPEC, AppSettingsStore
from model_platform.control_plane import ControlPlaneStore, ControlPlaneValidationError


def test_new_keys_have_documented_defaults() -> None:
    expected = {
        "tray_show_logo": True,
        "tray_windows": "usage",
        "tray_click": "panel",
        "quick_panel_shortcut": "",
        "panel_extra": True,
        "open_at_login": False,
        "dock_visible": True,
        "keep_awake": False,
        "lightweight_mode": False,
        "session_terminal": "system",
        "gpu_rendering": True,
        "provider_in_model_names": False,
        "bare_model_ids": False,
        "provider_first": False,
        "model_card_details": "full",
        "in_uncached": False,
        "image_model": "",
        "reply_style": "balanced",
        "timezone": "",
        "colorblind_safe": "none",
        "update_proxy": "",
        "named_proxies": "[]",
        "auto_check_updates": True,
        "update_source": "auto",
        "auto_backup": False,
        "backup_interval_hours": 24,
        "backup_scopes": "settings,providers,agents",
        "sync_provider": "none",
        "sync_s3_region": "us-east-1",
        "sync_s3_prefix": "opentalos/",
        "sync_github_path": "backups/",
    }
    for key, value in expected.items():
        assert SETTINGS_SPEC[key].default == value, key
        assert DEFAULT_SETTINGS[key] == value, key


def test_no_key_is_named_after_the_upstream_brand() -> None:
    assert all("magpie" not in key.lower() for key in SETTINGS_SPEC)


def test_every_key_belongs_to_exactly_one_group() -> None:
    grouped = [key for keys in GROUPS.values() for key in keys]
    assert sorted(grouped) == sorted(SETTINGS_SPEC)
    assert len(grouped) == len(set(grouped))


def _store(tmp_path) -> AppSettingsStore:
    return AppSettingsStore(ControlPlaneStore(tmp_path / "chat.db"))


@pytest.mark.parametrize(
    "key,value",
    [
        ("tray_windows", "usage,nope"),
        ("tray_windows", ""),
        ("tray_click", "dock"),
        ("quick_panel_shortcut", "cmd+cmd+k"),
        ("quick_panel_shortcut", "k"),
        ("timezone", "Mars/Olympus"),
        ("named_proxies", "not json"),
        ("named_proxies", json.dumps([{"name": "a", "url": "ftp://x"}])),
        ("named_proxies", json.dumps([{"name": "a", "url": "http://x"}, {"name": "a", "url": "http://y"}])),
        ("backup_scopes", "settings,nope"),
        ("session_terminal", "xterm"),
        ("sync_provider", "ftp"),
        ("update_source", "gitlab"),
        ("update_source_url", "ftp://mirror"),
        ("sync_github_repo", "not-a-repo"),
        ("backup_interval_hours", 0),
        ("image_model", "x" * 201),
        ("colorblind_safe", "rainbow"),
    ],
)
def test_invalid_values_are_rejected(tmp_path, key, value) -> None:
    with pytest.raises(ControlPlaneValidationError):
        _store(tmp_path).update({key: value})


def test_active_named_proxy_must_exist(tmp_path) -> None:
    with pytest.raises(ControlPlaneValidationError):
        _store(tmp_path).update({"active_named_proxy": "missing"})


def test_valid_values_round_trip(tmp_path) -> None:
    settings = _store(tmp_path)
    updated = settings.update(
        {
            "tray_windows": "usage,cost",
            "quick_panel_shortcut": "cmd+shift+space",
            "timezone": "America/New_York",
            "named_proxies": json.dumps([{"name": "work", "url": "http://127.0.0.1:8080"}]),
            "active_named_proxy": "work",
            "backup_scopes": "settings,library",
            "session_terminal": "custom",
            "session_terminal_command": "kitty --single-instance",
            "image_model": "openai/gpt-image-1",
        }
    )
    assert updated["tray_windows"] == "usage,cost"
    assert updated["active_named_proxy"] == "work"
    assert settings.get()["timezone"] == "America/New_York"


def test_shortcut_status_is_read_only_and_not_stored(tmp_path) -> None:
    store = _store(tmp_path)
    store.update({"quick_panel_shortcut": "cmd+k", "quick_panel_shortcut_status": "ok"})
    assert "quick_panel_shortcut_status" not in SETTINGS_SPEC
    assert "quick_panel_shortcut_status" not in store.get()
