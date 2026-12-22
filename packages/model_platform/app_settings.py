"""Persistent application preferences shared by the desktop UI and gateway.

`SETTINGS_SPEC` is the single source of truth: it drives the defaults, the
validation rules and the export whitelist. Adding or removing a setting means
editing this table only (012 FR-001..FR-008, 015 FR-001..FR-006).

Deliberately absent (015 plan §Deferred): dedicated search models and a plugin
download proxy. Neither has a consumer in this codebase, so exposing them would
be an empty shell.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from model_platform.control_plane import ControlPlaneStore, ControlPlaneValidationError

_KEY = "app_settings"
_SHORTCUT_KEY = "quick_panel_shortcut_status"

SettingKind = Literal["bool", "int", "enum", "color", "str", "proxy", "json"]


@dataclass(frozen=True)
class SettingSpec:
    kind: SettingKind
    default: Any
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    max_length: int | None = None


_TRAY_WINDOWS = ("usage", "cost", "status")
_BACKUP_SCOPES = ("settings", "providers", "agents", "library")
_SHORTCUT = re.compile(
    r"^(?:(?:cmd|ctrl|alt|shift)\+)+"
    r"(?:[a-z0-9]|space|enter|tab|esc|up|down|left|right|f(?:[1-9]|1[0-2]))$"
)
_GITHUB_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

SETTINGS_SPEC: dict[str, SettingSpec] = {
    # appearance
    "theme": SettingSpec("enum", "system", ("system", "light", "dark")),
    "accent": SettingSpec("color", ""),
    "text_size": SettingSpec("enum", "normal", ("small", "normal", "large")),
    "reduce_motion": SettingSpec("bool", False),
    "contrast": SettingSpec("enum", "system", ("system", "more", "normal")),
    "wallpaper": SettingSpec("str", ""),
    "ui_font": SettingSpec("str", ""),
    "code_font": SettingSpec("str", ""),
    "colorblind_safe": SettingSpec("enum", "none", ("none", "deutan", "protan", "tritan")),
    "language": SettingSpec("enum", "zh", ("zh", "en")),
    # sidebar
    "show_projects": SettingSpec("bool", True),
    "show_provider_search": SettingSpec("bool", True),
    # allowance / tray
    "allowance_display": SettingSpec("enum", "used", ("used", "left")),
    "tray_show_usage": SettingSpec("bool", True),
    "tray_show_cost": SettingSpec("bool", True),
    "tray_refresh_minutes": SettingSpec("int", 30, minimum=1, maximum=1440),
    "number_units": SettingSpec("enum", "compact", ("compact", "chinese")),
    "day_start": SettingSpec("int", 0, minimum=0, maximum=6),
    "quota_refresh_mode": SettingSpec("enum", "manual", ("auto", "manual")),
    "quota_refresh_minutes": SettingSpec("int", 30, minimum=1, maximum=1440),
    # tray / quick panel (015 US1)
    "tray_show_logo": SettingSpec("bool", True),
    "tray_show_pace": SettingSpec("bool", True),
    "tray_show_number": SettingSpec("bool", True),
    "tray_click": SettingSpec("enum", "panel", ("panel", "window")),
    "tray_windows": SettingSpec("str", "usage"),
    "startup_animation": SettingSpec("bool", True),
    "quick_panel_shortcut": SettingSpec("str", "", max_length=32),
    "panel_extra": SettingSpec("bool", True),
    # lifecycle (015 US2)
    "open_at_login": SettingSpec("bool", False),
    "quit_ask": SettingSpec("bool", True),
    "restore_agents_on_quit": SettingSpec("bool", False),
    "dock_visible": SettingSpec("bool", True),
    "keep_awake": SettingSpec("bool", False),
    "lightweight_mode": SettingSpec("bool", False),
    "wsl_agents": SettingSpec("bool", False),
    "session_terminal": SettingSpec(
        "enum", "system", ("system", "terminal", "iterm", "wt", "gnome", "custom")
    ),
    "session_terminal_command": SettingSpec("str", "", max_length=500),
    "gpu_rendering": SettingSpec("bool", True),
    # models / display (015 US3)
    "provider_in_model_names": SettingSpec("bool", True),
    "bare_model_ids": SettingSpec("bool", False),
    "provider_first": SettingSpec("bool", False),
    "model_card_details": SettingSpec("enum", "full", ("compact", "full")),
    "in_uncached": SettingSpec("bool", False),
    "image_model": SettingSpec("str", "", max_length=200),
    "reply_style": SettingSpec("enum", "balanced", ("concise", "balanced", "detailed")),
    "timezone": SettingSpec("str", ""),
    # network / updates (015 US4)
    "proxy": SettingSpec("proxy", ""),
    "disabled_models": SettingSpec("str", ""),
    "update_proxy": SettingSpec("proxy", ""),
    "named_proxies": SettingSpec("json", "[]"),
    "active_named_proxy": SettingSpec("str", ""),
    "auto_check_updates": SettingSpec("bool", True),
    "update_source": SettingSpec("enum", "auto", ("auto", "github", "mirror")),
    "update_source_url": SettingSpec("str", ""),
    # sync (015 US4)
    "auto_backup": SettingSpec("bool", False),
    "backup_interval_hours": SettingSpec("int", 24, minimum=1, maximum=720),
    "backup_scopes": SettingSpec("str", "settings,providers,agents"),
    "sync_provider": SettingSpec("enum", "none", ("none", "webdav", "s3", "github")),
    "sync_webdav_url": SettingSpec("str", ""),
    "sync_webdav_user": SettingSpec("str", ""),
    "sync_s3_endpoint": SettingSpec("str", ""),
    "sync_s3_region": SettingSpec("str", "us-east-1"),
    "sync_s3_bucket": SettingSpec("str", ""),
    "sync_s3_prefix": SettingSpec("str", "opentalos/"),
    "sync_github_repo": SettingSpec("str", ""),
    "sync_github_path": SettingSpec("str", "backups/"),
    # gateway reliability (016)
    "gateway_max_failover_attempts": SettingSpec("int", 3, minimum=1, maximum=10),
    "gateway_candidate_failure_threshold": SettingSpec("int", 3, minimum=1, maximum=20),
    "gateway_candidate_cooldown_seconds": SettingSpec("int", 60, minimum=1, maximum=3600),
    # desktop supervisor (016)
    "desktop_restart_limit": SettingSpec("int", 3, minimum=1, maximum=10),
    "desktop_restart_window_seconds": SettingSpec("int", 300, minimum=30, maximum=3600),
}

GROUPS: dict[str, tuple[str, ...]] = {
    "appearance": (
        "theme",
        "accent",
        "text_size",
        "reduce_motion",
        "contrast",
        "wallpaper",
        "ui_font",
        "code_font",
        "colorblind_safe",
        "language",
    ),
    "sidebar": ("show_projects", "show_provider_search"),
    "allowance": (
        "allowance_display",
        "number_units",
        "day_start",
    ),
    "tray": (
        "tray_show_usage",
        "tray_show_cost",
        "tray_refresh_minutes",
        "tray_show_logo",
        "tray_show_pace",
        "tray_show_number",
        "tray_click",
        "tray_windows",
        "startup_animation",
        "quick_panel_shortcut",
        "panel_extra",
    ),
    "lifecycle": (
        "open_at_login",
        "quit_ask",
        "restore_agents_on_quit",
        "dock_visible",
        "keep_awake",
        "lightweight_mode",
        "wsl_agents",
        "session_terminal",
        "session_terminal_command",
        "gpu_rendering",
        "desktop_restart_limit",
        "desktop_restart_window_seconds",
    ),
    "models": (
        "provider_in_model_names",
        "bare_model_ids",
        "provider_first",
        "model_card_details",
        "in_uncached",
        "image_model",
        "reply_style",
        "timezone",
        "disabled_models",
    ),
    "gateway": (
        "gateway_max_failover_attempts",
        "gateway_candidate_failure_threshold",
        "gateway_candidate_cooldown_seconds",
    ),
    "network": (
        "proxy",
        "update_proxy",
        "named_proxies",
        "active_named_proxy",
    ),
    "updates": ("auto_check_updates", "update_source", "update_source_url"),
    "sync": (
        "auto_backup",
        "backup_interval_hours",
        "backup_scopes",
        "sync_provider",
        "sync_webdav_url",
        "sync_webdav_user",
        "sync_s3_endpoint",
        "sync_s3_region",
        "sync_s3_bucket",
        "sync_s3_prefix",
        "sync_github_repo",
        "sync_github_path",
    ),
    "quota": ("quota_refresh_mode", "quota_refresh_minutes"),
}

DEFAULT_SETTINGS: dict[str, Any] = {
    key: copy.deepcopy(spec.default) for key, spec in SETTINGS_SPEC.items()
}

EXPORT_KEYS: tuple[str, ...] = tuple(sorted(SETTINGS_SPEC))


def _csv_subset(value: str, allowed: tuple[str, ...], key: str) -> str:
    parts = [part.strip() for part in value.split(",") if part.strip()]
    if not parts or any(part not in allowed for part in parts):
        raise ControlPlaneValidationError(
            f"{key} must be a comma separated subset of {', '.join(allowed)}"
        )
    if len(parts) != len(set(parts)):
        raise ControlPlaneValidationError(f"{key} must not repeat values")
    return ",".join(parts)


def _validate_shortcut(value: str, key: str) -> None:
    if not value:
        return
    lowered = value.lower()
    if len(lowered) > 32 or not _SHORTCUT.fullmatch(lowered):
        raise ControlPlaneValidationError(
            f"{key} must look like cmd+shift+space (at least one modifier and a key)"
        )
    modifiers = [part for part in lowered.split("+")[:-1]]
    if len(modifiers) != len(set(modifiers)):
        raise ControlPlaneValidationError(f"{key} must not repeat modifiers")


def validate_shortcut(value: str) -> None:
    """Public wrapper shared by the settings table and the desktop binder."""
    _validate_shortcut(value, "quick_panel_shortcut")


def _validate_timezone(value: str, key: str) -> None:
    if not value:
        return
    try:
        ZoneInfo(value)
    except Exception as error:
        raise ControlPlaneValidationError(f"{key} must be an IANA timezone") from error


def _validate_url(value: str, key: str) -> None:
    if not value:
        return
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ControlPlaneValidationError(f"{key} must be an http(s) URL")


def _validate_named_proxies(value: str, key: str) -> str:
    try:
        items = json.loads(value)
    except json.JSONDecodeError as error:
        raise ControlPlaneValidationError(f"{key} must be valid JSON") from error
    if not isinstance(items, list):
        raise ControlPlaneValidationError(f"{key} must be a JSON array")
    names: set[str] = set()
    cleaned: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            raise ControlPlaneValidationError(f"{key} entries must be objects")
        name = str(item.get("name") or "").strip()
        url = str(item.get("url") or "").strip()
        if not name or len(name) > 40:
            raise ControlPlaneValidationError(f"{key} entries need a name (<=40 chars)")
        if name in names:
            raise ControlPlaneValidationError(f"{key} names must be unique")
        _validate_proxy(url, key)
        if not url:
            raise ControlPlaneValidationError(f"{key} entries need a proxy URL")
        names.add(name)
        cleaned.append({"name": name, "url": url})
    return json.dumps(cleaned, ensure_ascii=False)


def _coerce(key: str, spec: SettingSpec, value: Any, *, strict: bool) -> Any:
    try:
        if spec.kind == "bool":
            if not isinstance(value, bool):
                raise ControlPlaneValidationError(f"{key} must be a boolean")
            return value
        if spec.kind == "int":
            number = int(value)
            if spec.minimum is not None and number < spec.minimum:
                raise ControlPlaneValidationError(
                    f"{key} must be {spec.minimum}-{spec.maximum}"
                )
            if spec.maximum is not None and number > spec.maximum:
                raise ControlPlaneValidationError(
                    f"{key} must be {spec.minimum}-{spec.maximum}"
                )
            return number
        if spec.kind == "enum":
            if value not in spec.choices:
                raise ControlPlaneValidationError(
                    f"{key} must be one of {', '.join(spec.choices)}"
                )
            return value
        if spec.kind == "color":
            text = str(value or "")
            if text and not re.fullmatch(r"#[0-9a-fA-F]{6}", text):
                raise ControlPlaneValidationError("accent must be a #rrggbb color")
            return text
        if spec.kind == "proxy":
            text = str(value or "")
            _validate_proxy(text, key)
            return text
        if spec.kind == "json":
            return _validate_named_proxies(str(value or "[]"), key)
        if not isinstance(value, str):
            raise ControlPlaneValidationError(f"{key} must be a string")
        text = value
        if spec.max_length is not None and len(text) > spec.max_length:
            raise ControlPlaneValidationError(
                f"{key} must be at most {spec.max_length} characters"
            )
        if key == "tray_windows":
            return _csv_subset(text, _TRAY_WINDOWS, key)
        if key == "backup_scopes":
            return _csv_subset(text, _BACKUP_SCOPES, key)
        if key == "quick_panel_shortcut":
            _validate_shortcut(text, key)
        if key == "timezone":
            _validate_timezone(text, key)
        if key in {"sync_webdav_url", "sync_s3_endpoint", "update_source_url"}:
            _validate_url(text, key)
        if key == "sync_github_repo" and text and not _GITHUB_REPO.fullmatch(text):
            raise ControlPlaneValidationError("sync_github_repo must be owner/repo")
        return text
    except ControlPlaneValidationError:
        if strict:
            raise
        return copy.deepcopy(spec.default)
    except (TypeError, ValueError) as error:
        if strict:
            raise ControlPlaneValidationError(f"{key} has an invalid value") from error
        return copy.deepcopy(spec.default)


def normalize(settings: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
    """Keep known keys, coerce/validate them, ignore everything else."""
    result: dict[str, Any] = {}
    for key, spec in SETTINGS_SPEC.items():
        result[key] = _coerce(key, spec, settings.get(key, spec.default), strict=strict)
    # Cross-field: the active named proxy must be one of the configured ones.
    if result["active_named_proxy"]:
        names = {
            item.get("name")
            for item in json.loads(result["named_proxies"])
            if isinstance(item, dict)
        }
        if result["active_named_proxy"] not in names:
            if strict:
                raise ControlPlaneValidationError("active_named_proxy must exist in named_proxies")
            result["active_named_proxy"] = ""
    return result


def unknown_keys(settings: dict[str, Any]) -> list[str]:
    return sorted(key for key in settings if key not in SETTINGS_SPEC)


class AppSettingsStore:
    def __init__(self, control: ControlPlaneStore) -> None:
        self.control = control

    def _stored(self) -> dict[str, Any]:
        raw = self.control.get_setting(_KEY)
        if not raw:
            return {}
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return value if isinstance(value, dict) else {}

    def get(self) -> dict[str, Any]:
        # Legacy rows may hold dead keys or invalid values: drop/repair on read.
        return normalize(self._stored(), strict=False)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        current = self.get()
        for key, value in patch.items():
            if key in SETTINGS_SPEC:
                current[key] = value
        updated = normalize(current)
        self.control.set_setting(_KEY, json.dumps(updated, ensure_ascii=False))
        return updated

    def reset(self) -> dict[str, Any]:
        defaults = copy.deepcopy(DEFAULT_SETTINGS)
        self.control.set_setting(_KEY, json.dumps(defaults, ensure_ascii=False))
        return defaults

    def replace(self, settings: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(settings, dict):
            raise ControlPlaneValidationError("settings must be an object")
        merged = {**copy.deepcopy(DEFAULT_SETTINGS), **{
            key: value for key, value in settings.items() if key in SETTINGS_SPEC
        }}
        replaced = normalize(merged)
        self.control.set_setting(_KEY, json.dumps(replaced, ensure_ascii=False))
        return replaced

    def effective_proxy(self) -> str | None:
        from model_platform.proxy_policy import proxy_for

        return proxy_for("global", self.get())

    def shortcut_status(self) -> str:
        """Read-only registration result written by the desktop shortcut layer."""
        return self.control.get_setting(_SHORTCUT_KEY) or "unset"

    def set_shortcut_status(self, status: str) -> None:
        if status not in {"unset", "ok", "conflict", "unavailable"}:
            raise ControlPlaneValidationError("invalid shortcut status")
        self.control.set_setting(_SHORTCUT_KEY, status)


def _validate_proxy(value: str, key: str) -> None:
    if value in {"", "direct"}:
        return
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https", "socks5"} or not parsed.netloc:
        raise ControlPlaneValidationError(
            f"{key} must be empty, direct, or an http(s)/socks5 URL"
        )
