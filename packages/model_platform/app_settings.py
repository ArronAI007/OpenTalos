"""Persistent application preferences shared by the desktop UI and gateway.

`SETTINGS_SPEC` is the single source of truth: it drives the defaults, the
validation rules and the export whitelist. Adding or removing a setting means
editing this table only (012 FR-001..FR-008).

Deliberately absent: dedicated image/search models. OpenTalos has no separate
routing for them yet, so exposing a setting would be an empty shell (FR-010).
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlparse

from model_platform.control_plane import ControlPlaneStore, ControlPlaneValidationError

_KEY = "app_settings"

SettingKind = Literal["bool", "int", "enum", "color", "str", "proxy"]


@dataclass(frozen=True)
class SettingSpec:
    kind: SettingKind
    default: Any
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None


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
    # models / network
    "disabled_models": SettingSpec("str", ""),
    "proxy": SettingSpec("proxy", ""),
}

DEFAULT_SETTINGS: dict[str, Any] = {
    key: copy.deepcopy(spec.default) for key, spec in SETTINGS_SPEC.items()
}

EXPORT_KEYS: tuple[str, ...] = tuple(sorted(SETTINGS_SPEC))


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
        if not isinstance(value, str):
            raise ControlPlaneValidationError(f"{key} must be a string")
        return value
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
        proxy = str(self.get().get("proxy") or "").strip()
        if not proxy or proxy == "direct":
            return None
        return proxy


def _validate_proxy(value: str, key: str) -> None:
    if value in {"", "direct"}:
        return
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https", "socks5"} or not parsed.netloc:
        raise ControlPlaneValidationError(
            f"{key} must be empty, direct, or an http(s)/socks5 URL"
        )
