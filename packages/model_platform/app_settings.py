"""Persistent application preferences shared by the desktop UI and gateway."""

from __future__ import annotations

import copy
import json
import re
from typing import Any
from urllib.parse import urlparse

from model_platform.control_plane import ControlPlaneStore, ControlPlaneValidationError

_KEY = "app_settings"

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "system",
    "accent": "",
    "text_size": "normal",
    "reduce_motion": False,
    "colorblind": False,
    "provider_in_model_names": True,
    "day_start": 0,
    "number_units": "compact",
    "allowance_display": "used",
    "tray_show_usage": True,
    "tray_show_cost": True,
    "quota_refresh_mode": "manual",
    "quota_refresh_minutes": 30,

    "contrast": "system",
    "wallpaper": "",
    "ui_font": "",
    "code_font": "",
    "language": "zh",
    "loading_bird": True,
    "tray_click": "panel",
    "quick_panel_shortcut": "",
    "panel_artifacts": True,
    "bar_icon": True,
    "open_at_login": False,
    "gateway_paused": False,
    "quit_ask": True,
    "restore_agents_on_quit": True,
    "dock": False,
    "lightweight": False,
    "keep_awake": False,
    "wsl_agents": False,
    "session_terminal": "",
    "gpu_rendering": True,
    "model_ids_as_names": False,
    "provider_before_model": False,
    "tray_windows": "",
    "tray_refresh_minutes": 30,
    "tray_logos": True,
    "tray_bird": True,
    "tray_claude_logo": True,
    "tray_pace": True,
    "tray_number": False,
    "total_currency": "USD",
    "card_details": "",
    "in_uncached": False,
    "timezone": "",
    "github_token": "",
    "named_proxies": "[]",
    "bare_model_ids": False,
    "image_model": "",
    "search_model": "",
    "disabled_models": "",
    "reply_style": "normal",
    "sync_provider": "",
    "show_projects": True,
    "show_provider_search": True,
    "proxy": "",
    "plugin_proxy": "",
    "update_proxy": "",
    "update_source": "auto",
    "auto_check_updates": True,
    "auto_backup": True,
}

_BOOL_KEYS = {
    "reduce_motion",
    "colorblind",
    "provider_in_model_names",
    "auto_check_updates",
    "auto_backup",
    "tray_show_usage",
    "tray_show_cost",
    "loading_bird",
    "panel_artifacts",
    "bar_icon",
    "open_at_login",
    "gateway_paused",
    "quit_ask",
    "restore_agents_on_quit",
    "dock",
    "lightweight",
    "keep_awake",
    "wsl_agents",
    "gpu_rendering",
    "model_ids_as_names",
    "provider_before_model",
    "tray_logos",
    "tray_bird",
    "tray_claude_logo",
    "tray_pace",
    "tray_number",
    "in_uncached",
    "bare_model_ids",
    "show_projects",
    "show_provider_search",
}
_PROXY_KEYS = {"proxy", "plugin_proxy", "update_proxy"}


class AppSettingsStore:
    def __init__(self, control: ControlPlaneStore) -> None:
        self.control = control

    def get(self) -> dict[str, Any]:
        raw = self.control.get_setting(_KEY)
        stored: dict[str, Any] = {}
        if raw:
            try:
                value = json.loads(raw)
                if isinstance(value, dict):
                    stored = value
            except json.JSONDecodeError:
                stored = {}
        return {**copy.deepcopy(DEFAULT_SETTINGS), **stored}

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        current = self.get()
        for key, value in patch.items():
            if key not in DEFAULT_SETTINGS:
                raise ControlPlaneValidationError(f"unknown setting: {key}")
            current[key] = value
        _validate(current)
        self.control.set_setting(_KEY, json.dumps(current, ensure_ascii=False))
        return current

    def reset(self) -> dict[str, Any]:
        current = copy.deepcopy(DEFAULT_SETTINGS)
        self.control.set_setting(_KEY, json.dumps(current, ensure_ascii=False))
        return current

    def replace(self, settings: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(settings, dict):
            raise ControlPlaneValidationError("settings must be an object")
        current = {**copy.deepcopy(DEFAULT_SETTINGS), **settings}
        _validate(current)
        self.control.set_setting(_KEY, json.dumps(current, ensure_ascii=False))
        return current

    def effective_proxy(self) -> str | None:
        proxy = str(self.get().get("proxy") or "").strip()
        if not proxy or proxy == "direct":
            return None
        return proxy


def _validate(settings: dict[str, Any]) -> None:
    if settings["theme"] not in {"system", "light", "dark"}:
        raise ControlPlaneValidationError("theme must be system, light, or dark")
    accent = str(settings.get("accent") or "")
    if accent and not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        raise ControlPlaneValidationError("accent must be a #rrggbb color")
    if settings["text_size"] not in {"small", "normal", "large"}:
        raise ControlPlaneValidationError("text_size must be small, normal, or large")
    if settings["number_units"] not in {"compact", "chinese"}:
        raise ControlPlaneValidationError("number_units must be compact or chinese")
    if settings["allowance_display"] not in {"used", "left"}:
        raise ControlPlaneValidationError("allowance_display must be used or left")
    if settings["quota_refresh_mode"] not in {"auto", "manual"}:
        raise ControlPlaneValidationError("quota_refresh_mode must be auto or manual")
    try:
        minutes = int(settings["quota_refresh_minutes"])
    except (TypeError, ValueError) as error:
        raise ControlPlaneValidationError("quota_refresh_minutes must be >= 1") from error
    if not 1 <= minutes <= 1440:
        raise ControlPlaneValidationError("quota_refresh_minutes must be 1-1440")
    settings["quota_refresh_minutes"] = minutes
    try:
        day_start = int(settings["day_start"])
    except (TypeError, ValueError) as error:
        raise ControlPlaneValidationError("day_start must be 0-6") from error
    if not 0 <= day_start <= 6:
        raise ControlPlaneValidationError("day_start must be 0-6")
    settings["day_start"] = day_start
    if settings["update_source"] not in {"auto", "site", "github"}:
        raise ControlPlaneValidationError("update_source must be auto, site, or github")
    for key in _BOOL_KEYS:
        if not isinstance(settings.get(key), bool):
            raise ControlPlaneValidationError(f"{key} must be a boolean")
    if settings.get("contrast") not in {"system", "more", "normal"}:
        raise ControlPlaneValidationError("contrast must be system, more, or normal")
    if settings.get("tray_click") not in {"panel", "window"}:
        raise ControlPlaneValidationError("tray_click must be panel or window")
    try:
        tray_minutes = int(settings.get("tray_refresh_minutes", 30))
    except (TypeError, ValueError) as error:
        raise ControlPlaneValidationError("tray_refresh_minutes must be >= 1") from error
    if not 1 <= tray_minutes <= 1440:
        raise ControlPlaneValidationError("tray_refresh_minutes must be 1-1440")
    settings["tray_refresh_minutes"] = tray_minutes
    for key in _PROXY_KEYS:
        _validate_proxy(str(settings.get(key) or ""), key)


def _validate_proxy(value: str, key: str) -> None:
    if value in {"", "direct"}:
        return
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https", "socks5"} or not parsed.netloc:
        raise ControlPlaneValidationError(
            f"{key} must be empty, direct, or an http(s)/socks5 URL"
        )
