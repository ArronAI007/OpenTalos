"""System tray integration for the OpenTalos desktop application."""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import pystray
from PIL import Image, ImageDraw, ImageFont

from apps.desktop.config import DesktopConfig
from apps.desktop.controller import DesktopController

WINDOW_KEYS = ("usage", "cost", "status")
TRAY_DEFAULTS: dict[str, Any] = {
    "tray_show_usage": True,
    "tray_show_cost": True,
    "tray_show_logo": True,
    "tray_show_pace": True,
    "tray_show_number": True,
    "tray_click": "panel",
    "tray_windows": "usage,cost,status",
    "tray_refresh_minutes": 30,
}


def selected_windows(settings: dict[str, Any]) -> list[str]:
    """Ordered window names, falling back to `usage` for empty/unknown values."""
    raw = str(settings.get("tray_windows", TRAY_DEFAULTS["tray_windows"]))
    windows = [part.strip() for part in raw.split(",") if part.strip() in WINDOW_KEYS]
    return windows or ["usage"]


def refresh_seconds(settings: dict[str, Any]) -> int:
    try:
        minutes = int(settings.get("tray_refresh_minutes", 30))
    except (TypeError, ValueError):
        minutes = 30
    if settings.get("lightweight_mode"):
        minutes = max(minutes, 60)
    return max(60, min(minutes, 1440) * 60)


def _compact(number: float) -> str:
    for limit, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if abs(number) >= limit:
            return f"{number / limit:.1f}{suffix}".replace(".0", "")
    return str(int(number))


def usage_label(settings: dict[str, Any], usage: dict[str, Any]) -> str:
    """Menu label for the selected windows; keeps the legacy "Usage hidden" state."""
    if not settings.get("tray_show_usage", True):
        return "Usage hidden"
    windows = selected_windows(settings)
    parts: list[str] = []
    if "usage" in windows:
        parts.append(f"Usage: {usage.get('total_tokens', 0)} tokens")
    if "cost" in windows and settings.get("tray_show_cost", True):
        parts.append(
            f"{usage.get('currency', 'USD')} {float(usage.get('cost_usd') or 0):.4f}"
        )
    return " · ".join(parts) or "Usage hidden"


def tray_image(
    root: Path,
    settings: dict[str, Any] | None = None,
    usage: dict[str, Any] | None = None,
) -> Image.Image:
    """Pure-ish icon composition: logo, pace bar and number badge are optional."""
    settings = {**TRAY_DEFAULTS, **(settings or {})}
    usage = usage or {}
    size = 64
    if settings.get("tray_show_logo", True):
        icon_path = root / "assets" / "icon" / "opentalos.png"
        try:
            image = Image.open(icon_path).convert("RGBA").resize((size, size))
        except Exception:
            image = _fallback_logo(size)
    else:
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if settings.get("tray_show_pace", True) and usage:
        cost = float(usage.get("cost_usd") or 0)
        width = max(2, int(size * min(1.0, cost / 10.0)))
        draw.rectangle((2, size - 6, 2 + width, size - 3), fill=(56, 189, 148, 255))
    if settings.get("tray_show_number", True) and usage:
        tokens = float(usage.get("total_tokens") or 0)
        if tokens:
            _draw_badge(draw, _compact(tokens), size)
    return image


def _fallback_logo(size: int) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((7, 7, size - 7, size - 7), fill=(32, 32, 36, 255))
    draw.text((size // 2 - 6, size // 2 - 10), "O", fill=(255, 255, 255, 255))
    return image


def _draw_badge(draw: ImageDraw.ImageDraw, text: str, size: int) -> None:
    try:
        font = ImageFont.load_default(size=16)
    except TypeError:  # Pillow < 10.1 has no size argument
        font = ImageFont.load_default()
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    width, height = right - left, bottom - top
    draw.rectangle((size - width - 4, size - height - 4, size, size), fill=(0, 0, 0, 200))
    draw.text((size - width - 2, size - height - 3), text, fill=(255, 255, 255, 255), font=font)


class DesktopTray:
    """Small tray controller with dynamic API and web health labels."""

    def __init__(
        self,
        config: DesktopConfig,
        controller: DesktopController,
        *,
        settings: dict[str, Any] | None = None,
    ) -> None:
        self.config = config
        self.controller = controller
        self._status = {"api": False, "gateway": False, "web": False}
        self._usage: dict[str, Any] = {"total_tokens": 0, "cost_usd": 0.0, "currency": "USD"}
        self._settings = {**TRAY_DEFAULTS, **(settings or {})}
        self._icon = pystray.Icon(
            "opentalos",
            tray_image(config.resource_root, self._settings, self._usage),
            "OpenTalos",
            menu=self._menu(),
        )

    @property
    def default_action(self) -> str:
        return "panel" if self._settings.get("tray_click") == "panel" else "window"

    def start(self) -> None:
        self._icon.run_detached()
        threading.Thread(target=self._usage_loop, daemon=True).start()

    def stop(self) -> None:
        self._icon.stop()

    def apply_settings(self, settings: dict[str, Any]) -> None:
        self._settings = {**TRAY_DEFAULTS, **settings}
        self._icon.icon = tray_image(self.config.resource_root, self._settings, self._usage)
        try:
            self._icon.menu = self._menu()
            self._icon.update_menu()
        except Exception:  # noqa: BLE001 - menus are best effort on some backends
            pass

    def update_status(self, status: dict[str, bool]) -> None:
        self._status = status
        api = "ready" if status.get("api") else "offline"
        gateway = "ready" if status.get("gateway") else "offline"
        web = "ready" if status.get("web") else "offline"
        self._icon.title = f"OpenTalos\nAPI: {api}\nGateway: {gateway}\nWeb: {web}"
        try:
            self._icon.update_menu()
        except Exception:  # noqa: BLE001
            pass

    def _menu(self) -> pystray.Menu:
        default = self._quick if self.default_action == "panel" else self._open
        windows = selected_windows(self._settings)
        items: list[Any] = [
            pystray.MenuItem("Open OpenTalos", self._open, default=default is self._open),
            pystray.MenuItem("Quick panel", self._quick, default=default is self._quick),
        ]
        if "usage" in windows or "cost" in windows:
            items.append(pystray.MenuItem(self._usage_label, None, enabled=False))
        if "status" in windows:
            items.extend(
                [
                    pystray.MenuItem(self._api_label, None, enabled=False),
                    pystray.MenuItem(self._gateway_label, None, enabled=False),
                    pystray.MenuItem(self._web_label, None, enabled=False),
                ]
            )
        items.extend(
            [
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Restart services", self._restart),
                pystray.MenuItem("Quit", self._quit),
            ]
        )
        return pystray.Menu(*items)

    def _open(self, _icon: Any = None, _item: Any = None) -> None:
        self.controller.show_main()

    def _quick(self, _icon: Any = None, _item: Any = None) -> None:
        self.controller.show_quick()

    def _usage_loop(self) -> None:
        while True:
            try:
                with urllib.request.urlopen(
                    f"{self.config.api_url}/api/model-control/usage", timeout=5
                ) as response:
                    self._usage = json.loads(response.read().decode("utf-8"))
                with urllib.request.urlopen(
                    f"{self.config.api_url}/api/settings", timeout=5
                ) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                    self.apply_settings(payload.get("settings", self._settings))
            except Exception:  # noqa: BLE001 - offline services keep the last values
                pass
            time.sleep(refresh_seconds(self._settings))

    def _usage_label(self, _item: Any) -> str:
        return usage_label(self._settings, self._usage)

    def _restart(self, _icon: Any, _item: Any) -> None:
        self.controller.restart_services()

    def _quit(self, _icon: Any, _item: Any) -> None:
        self.controller.request_quit()

    def _api_label(self, _item: Any) -> str:
        return f"API: {'ready' if self._status.get('api') else 'offline'}"

    def _web_label(self, _item: Any) -> str:
        return f"Web: {'ready' if self._status.get('web') else 'offline'}"

    def _gateway_label(self, _item: Any) -> str:
        return f"Gateway: {'ready' if self._status.get('gateway') else 'offline'}"


def _tray_image(root: Path) -> Image.Image:
    """Backwards-compatible helper used before settings existed."""
    return tray_image(root)
