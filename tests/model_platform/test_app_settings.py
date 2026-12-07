"""Settings registry contract (012 FR-004..FR-011)."""

from __future__ import annotations

from pathlib import Path

import pytest

from model_platform.app_settings import SETTINGS_SPEC, AppSettingsStore
from model_platform.control_plane import ControlPlaneStore, ControlPlaneValidationError

EXPECTED_KEYS = sorted(
    [
        "theme",
        "accent",
        "text_size",
        "reduce_motion",
        "day_start",
        "number_units",
        "allowance_display",
        "tray_show_usage",
        "tray_show_cost",
        "quota_refresh_mode",
        "quota_refresh_minutes",
        "contrast",
        "wallpaper",
        "ui_font",
        "code_font",
        "language",
        "tray_refresh_minutes",
        "disabled_models",
        "show_projects",
        "show_provider_search",
        "proxy",
    ]
)

DEAD_KEYS = [
    "colorblind",
    "image_model",
    "search_model",
    "reply_style",
    "in_uncached",
    "timezone",
    "github_token",
    "tray_pace",
]


def test_settings_key_snapshot() -> None:
    assert sorted(SETTINGS_SPEC) == EXPECTED_KEYS


def test_dead_keys_are_gone() -> None:
    for key in DEAD_KEYS:
        assert key not in SETTINGS_SPEC


def test_unknown_setting_is_ignored(tmp_path: Path) -> None:
    store = AppSettingsStore(ControlPlaneStore(tmp_path / "chat.db"))
    updated = store.update({"theme": "dark", "reply_style": "chatty"})
    assert updated["theme"] == "dark"
    assert "reply_style" not in updated


def test_invalid_value_rejects_the_whole_patch(tmp_path: Path) -> None:
    store = AppSettingsStore(ControlPlaneStore(tmp_path / "chat.db"))
    with pytest.raises(ControlPlaneValidationError):
        store.update({"theme": "dark", "day_start": "noon"})
    assert store.get()["theme"] == "system"


def test_legacy_stored_keys_are_dropped_on_read(tmp_path: Path) -> None:
    control = ControlPlaneStore(tmp_path / "chat.db")
    control.set_setting(
        "app_settings",
        '{"theme": "dark", "image_model": "dall-e", "tray_pace": true, "day_start": 99}',
    )
    settings = AppSettingsStore(control).get()
    assert settings["theme"] == "dark"
    assert "image_model" not in settings
    assert settings["day_start"] == 0  # invalid stored value falls back


def test_image_and_search_model_settings_are_not_exposed(tmp_path: Path) -> None:
    # No separate routing exists yet, so these keys must not appear at all.
    assert "image_model" not in SETTINGS_SPEC
    assert "search_model" not in SETTINGS_SPEC
    store = AppSettingsStore(ControlPlaneStore(tmp_path / "chat.db"))
    updated = store.update({"image_model": "dall-e", "search_model": "tavily"})
    assert "image_model" not in updated
    assert "search_model" not in updated
