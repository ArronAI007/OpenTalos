"""Platform-specific desktop actions and capability reporting (015 US2/T030).

Each action reports `{available: bool, reason?: str}` so the settings UI can
disable unsupported rows with a readable explanation instead of failing
silently. Real side effects land in 015 US2; capabilities are stable now.
"""

from __future__ import annotations

import importlib.util
import sys

_DESKTOP_PLATFORMS = {"darwin", "win32", "linux"}

_CAPABILITIES: dict[str, str | None] = {
    "open_at_login": None,
    "dock_visible": "仅 macOS 支持隐藏 Dock 图标",
    "keep_awake": None,
    "session_terminal": None,
    "gpu_rendering": "仅 Linux (WebKitGTK) 支持运行时切换",
    "wsl_agents": "仅 Windows 支持 WSL",
    "quick_panel_shortcut": None,
}


def capabilities(platform_name: str | None = None) -> dict[str, dict]:
    """Return availability for each desktop-bound setting."""
    platform = platform_name or sys.platform
    result: dict[str, dict] = {}
    for key, unavailable_reason in _CAPABILITIES.items():
        if platform not in _DESKTOP_PLATFORMS:
            result[key] = {"available": False, "reason": "桌面端功能"}
            continue
        if key == "dock_visible" and platform == "darwin":
            result[key] = {"available": True}
            continue
        if key == "gpu_rendering" and platform == "linux":
            result[key] = {"available": True}
            continue
        if key == "wsl_agents" and platform == "win32":
            result[key] = {"available": True}
            continue
        if key in {"dock_visible", "gpu_rendering", "wsl_agents"}:
            result[key] = {"available": False, "reason": unavailable_reason}
            continue
        if key == "quick_panel_shortcut" and importlib.util.find_spec("pynput") is None:
            result[key] = {"available": False, "reason": "缺少 pynput 依赖"}
            continue
        result[key] = {"available": True}
    return result
