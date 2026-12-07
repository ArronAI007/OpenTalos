"""Settings registry contract (012 FR-004..FR-011, extended by 015)."""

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

# Still absent after 015: no consumer (search model / plugin proxy / brand),
# or replaced by a renamed key (colorblind_safe, tray_show_pace).
DEAD_KEYS = [
    "colorblind",
    "search_model",
    "plugin_proxy",
    "github_token",
    "tray_pace",
]


def test_settings_key_snapshot() -> None:
    # 012's keys must all survive; 015 adds more.
    assert set(EXPECTED_KEYS) <= set(SETTINGS_SPEC)
    assert len(SETTINGS_SPEC) > len(EXPECTED_KEYS)


def test_dead_keys_are_gone() -> None:
    for key in DEAD_KEYS:
        assert key not in SETTINGS_SPEC


def test_unknown_setting_is_ignored(tmp_path: Path) -> None:
    store = AppSettingsStore(ControlPlaneStore(tmp_path / "chat.db"))
    updated = store.update({"theme": "dark", "search_model": "chatty"})
    assert updated["theme"] == "dark"
    assert "search_model" not in updated


def test_invalid_value_rejects_the_whole_patch(tmp_path: Path) -> None:
    store = AppSettingsStore(ControlPlaneStore(tmp_path / "chat.db"))
    with pytest.raises(ControlPlaneValidationError):
        store.update({"theme": "dark", "day_start": "noon"})
    assert store.get()["theme"] == "system"


def test_legacy_stored_keys_are_dropped_on_read(tmp_path: Path) -> None:
    control = ControlPlaneStore(tmp_path / "chat.db")
    control.set_setting(
        "app_settings",
        '{"theme": "dark", "search_model": "tavily", "tray_pace": true, "day_start": 99}',
    )
    settings = AppSettingsStore(control).get()
    assert settings["theme"] == "dark"
    assert "search_model" not in settings
    assert settings["day_start"] == 0  # invalid stored value falls back


def test_image_model_is_exposed_but_search_model_is_not(tmp_path: Path) -> None:
    # 015 wires image_model into the media backend; search has no consumer yet.
    assert "image_model" in SETTINGS_SPEC
    assert "search_model" not in SETTINGS_SPEC
    store = AppSettingsStore(ControlPlaneStore(tmp_path / "chat.db"))
    updated = store.update({"image_model": "openai/gpt-image-1", "search_model": "tavily"})
    assert updated["image_model"] == "openai/gpt-image-1"
    assert "search_model" not in updated
