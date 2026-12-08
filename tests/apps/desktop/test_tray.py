"""Tray display items, click behaviour and refresh interval (015 T017)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from apps.desktop.tray import (
    DesktopTray,
    refresh_seconds,
    selected_windows,
    tray_image,
    usage_label,
)


def _settings(**overrides):
    base = {
        "tray_show_usage": True,
        "tray_show_cost": True,
        "tray_show_logo": True,
        "tray_show_pace": True,
        "tray_show_number": True,
        "tray_click": "panel",
        "tray_windows": "usage,cost,status",
        "tray_refresh_minutes": 30,
    }
    base.update(overrides)
    return base


USAGE = {"total_tokens": 12345, "cost_usd": 2.5, "currency": "CNY"}


def test_window_selection_defaults_and_ignores_unknown() -> None:
    assert selected_windows(_settings(tray_windows="cost,status")) == ["cost", "status"]
    assert selected_windows(_settings(tray_windows="bogus")) == ["usage"]
    assert selected_windows(_settings(tray_windows="")) == ["usage"]


def test_image_elements_change_pixels(tmp_path: Path) -> None:
    plain = tray_image(
        tmp_path,
        _settings(tray_show_number=False, tray_show_pace=False, tray_show_logo=False),
        USAGE,
    )
    numbered = tray_image(tmp_path, _settings(tray_show_number=True), USAGE)
    paced = tray_image(tmp_path, _settings(tray_show_pace=True), USAGE)
    assert plain.tobytes() != numbered.tobytes()
    assert plain.tobytes() != paced.tobytes()


def test_image_is_stable_without_usage_numbers(tmp_path: Path) -> None:
    a = tray_image(tmp_path, _settings(tray_show_number=False, tray_show_pace=False), USAGE)
    b = tray_image(tmp_path, _settings(tray_show_number=False, tray_show_pace=False), USAGE)
    assert a.tobytes() == b.tobytes()


def test_usage_label_respects_window_selection() -> None:
    assert usage_label(_settings(tray_windows="usage"), USAGE) == "Usage: 12345 tokens"
    assert usage_label(_settings(tray_windows="cost"), USAGE) == "CNY 2.5000"
    assert usage_label(_settings(tray_show_usage=False), USAGE) == "Usage hidden"


def test_refresh_seconds_uses_minutes_with_floor() -> None:
    assert refresh_seconds(_settings(tray_refresh_minutes=1)) == 60
    assert refresh_seconds(_settings(tray_refresh_minutes=30)) == 1800
    assert refresh_seconds(_settings(tray_refresh_minutes=0)) == 60


def test_click_behaviour_default_item(tmp_path: Path) -> None:
    config = SimpleNamespace(resource_root=tmp_path, api_url="http://127.0.0.1:1")
    controller = SimpleNamespace(show_main=lambda: None, show_quick=lambda: None)
    panel = DesktopTray(config, controller, settings=_settings(tray_click="panel"))
    window = DesktopTray(config, controller, settings=_settings(tray_click="window"))
    assert panel.default_action == "panel"
    assert window.default_action == "window"


def test_apply_settings_rebuilds_labels(tmp_path: Path) -> None:
    config = SimpleNamespace(resource_root=tmp_path, api_url="http://127.0.0.1:1")
    controller = SimpleNamespace(show_main=lambda: None, show_quick=lambda: None)
    tray = DesktopTray(config, controller, settings=_settings())
    tray.apply_settings(_settings(tray_show_usage=False))
    assert tray._usage_label(None) == "Usage hidden"
