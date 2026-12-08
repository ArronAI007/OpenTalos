"""Platform-specific desktop actions and capability reporting (015 US2/T030).

Each action reports `{available: bool, reason?: str}` so the settings UI can
disable unsupported rows with a readable explanation instead of failing
silently. Real side effects land in 015 US2; capabilities are stable now.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_DESKTOP_PLATFORMS = {"darwin", "win32", "linux"}

_CAPABILITIES: dict[str, str | None] = {
    "open_at_login": None,
    "dock_visible": "仅 macOS 支持隐藏 Dock 图标",
    "keep_awake": None,
    "session_terminal": None,
    "gpu_rendering": "仅 Linux (WebKitGTK) 支持运行时切换",
    "wsl_agents": "WSL Agent 支持尚未实现",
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
        if key in {"dock_visible", "gpu_rendering", "wsl_agents"}:
            result[key] = {"available": False, "reason": unavailable_reason}
            continue
        if key == "quick_panel_shortcut" and importlib.util.find_spec("pynput") is None:
            result[key] = {"available": False, "reason": "缺少 pynput 依赖"}
            continue
        result[key] = {"available": True}
    return result


def _resolve_platform(platform_name: str | None) -> str:
    return platform_name or sys.platform


def _autostart_plist(label: str, command: list[str]) -> str:
    from xml.sax.saxutils import escape

    arguments = "".join(f"    <string>{escape(arg)}</string>\n" for arg in command)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"\n'
        '  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        "<dict>\n"
        "  <key>Label</key><string>{label}</string>\n"
        "  <key>ProgramArguments</key>\n"
        "  <array>\n{arguments}  </array>\n"
        "  <key>RunAtLoad</key><true/>\n"
        "</dict>\n"
        "</plist>\n"
    ).format(label=label, arguments=arguments)


def default_app_command() -> list[str]:
    """Launch command for login items; frozen builds are already the app."""
    import os

    if getattr(sys, "frozen", False) or os.environ.get("OPENTALOS_FROZEN") == "1":
        return [sys.executable]
    return [sys.executable, "-m", "apps.desktop"]


def set_autostart(
    enabled: bool,
    *,
    platform_name: str | None = None,
    home: Path | None = None,
    app_command: list[str] | None = None,
    run=None,
    registry=None,
) -> dict:
    """Add or remove the login item; idempotent on every platform."""
    platform = _resolve_platform(platform_name)
    home = Path(home) if home is not None else Path.home()
    command = app_command or default_app_command()
    runner = run or (lambda args: None)
    if platform == "darwin":
        plist = home / "Library" / "LaunchAgents" / "ai.opentalos.desktop.plist"
        if enabled:
            plist.parent.mkdir(parents=True, exist_ok=True)
            plist.write_text(_autostart_plist("ai.opentalos.desktop", command))
            runner(["launchctl", "load", str(plist)])
        else:
            if plist.exists():
                plist.unlink()
            runner(["launchctl", "unload", str(plist)])
        return {"ok": True}
    if platform == "linux":
        desktop = home / ".config" / "autostart" / "opentalos.desktop"
        if enabled:
            import shlex

            desktop.parent.mkdir(parents=True, exist_ok=True)
            desktop.write_text(
                "[Desktop Entry]\nType=Application\nName=OpenTalos\n"
                f"Exec={shlex.join(command)}\nX-GNOME-Autostart-enabled=true\n"
            )
        elif desktop.exists():
            desktop.unlink()
        return {"ok": True}
    if platform == "win32":
        if registry is None:
            import winreg as registry  # type: ignore[no-redef]
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        try:
            if enabled:
                with registry.CreateKey(registry.HKEY_CURRENT_USER, key_path) as key:
                    registry.SetValueEx(key, "OpenTalos", 0, registry.REG_SZ, " ".join(command))
            else:
                with registry.OpenKey(registry.HKEY_CURRENT_USER, key_path) as key:
                    registry.DeleteValue(key, "OpenTalos")
        except FileNotFoundError:
            pass
        return {"ok": True}
    return {"ok": False, "reason": "当前平台不支持开机启动"}


def _macos_appkit():
    """Best-effort NSApplication wrapper; failures surface as unavailable."""
    import ctypes
    import ctypes.util

    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.objc_msgSend.restype = ctypes.c_void_p
    app_class = objc.objc_getClass(b"NSApplication")
    shared = objc.sel_registerName(b"sharedApplication")
    policy_sel = objc.sel_registerName(b"setActivationPolicy:")
    app = objc.objc_msgSend(app_class, shared)

    class _App:
        def setActivationPolicy(self, policy: int) -> None:
            objc.objc_msgSend(ctypes.c_void_p(app), policy_sel, policy)

    return _App()


def set_dock_visible(visible: bool, *, platform_name: str | None = None, appkit=None) -> dict:
    platform = _resolve_platform(platform_name)
    if platform != "darwin":
        return {"ok": False, "reason": "仅 macOS 支持隐藏 Dock 图标"}
    try:
        app = appkit or _macos_appkit()
        app.setActivationPolicy(0 if visible else 1)
    except Exception as error:  # noqa: BLE001 - platform call may be unavailable
        return {"ok": False, "reason": str(error)}
    return {"ok": True}


class KeepAwake:
    """Prevent idle sleep while the app runs, restoring state on stop."""

    def __init__(self, *, platform_name: str | None = None, spawn=None) -> None:
        self.platform = _resolve_platform(platform_name)
        self._spawn = spawn
        self._process = None

    def _command(self) -> list[str]:
        if self.platform == "darwin":
            return ["caffeinate", "-di"]
        if self.platform == "win32":
            return []
        return ["systemd-inhibit", "--what=idle:sleep", "--why=OpenTalos", "sleep", "infinity"]

    def start(self) -> dict:
        if self._process is not None:
            return {"ok": True}
        if self.platform == "win32":
            try:
                import ctypes

                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
            except Exception as error:  # noqa: BLE001
                return {"ok": False, "reason": str(error)}
            return {"ok": True}
        command = self._command()
        spawn = self._spawn
        if spawn is None:
            import subprocess

            spawn = lambda args: subprocess.Popen(  # noqa: E731
                args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        try:
            self._process = spawn(command)
        except Exception as error:  # noqa: BLE001
            return {"ok": False, "reason": str(error)}
        return {"ok": True}

    def stop(self) -> None:
        if self.platform == "win32":
            try:
                import ctypes

                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            except Exception:  # noqa: BLE001
                pass
            return
        if self._process is not None:
            try:
                self._process.terminate()
            except Exception:  # noqa: BLE001
                pass
            self._process = None


def terminal_command(
    path: str, settings: dict, platform_name: str | None = None
) -> list[str]:
    """Resolve the terminal launch command for an absolute session directory."""
    platform = _resolve_platform(platform_name)
    choice = str(settings.get("session_terminal") or "system")
    if choice == "custom":
        import shlex

        custom = str(settings.get("session_terminal_command") or "").strip()
        if not custom:
            raise ValueError("session_terminal_command is required for the custom terminal")
        return [*shlex.split(custom), path]
    if platform == "darwin":
        app = "iTerm" if choice == "iterm" else "Terminal"
        return ["open", "-a", app, path]
    if platform == "win32":
        if choice == "wt":
            return ["wt", "-d", path]
        return ["cmd", "/c", "start", "cmd", "/k", "cd", "/d", path]
    command = {
        "gnome": "gnome-terminal",
        "terminal": "x-terminal-emulator",
        "iterm": "x-terminal-emulator",
        "system": "x-terminal-emulator",
    }.get(choice, "x-terminal-emulator")
    return [command, "--working-directory", path]


def web_environment(settings: dict, platform_name: str | None = None) -> dict[str, str]:
    """Environment for the web service; only Linux can disable compositing."""
    if _resolve_platform(platform_name) != "linux":
        return {}
    return gpu_environment(bool(settings.get("gpu_rendering", True)), "linux").get("env", {})


def gpu_environment(enabled: bool, platform_name: str | None = None) -> dict:
    platform = _resolve_platform(platform_name)
    if platform != "linux":
        return {"ok": False, "reason": "仅 Linux (WebKitGTK) 支持运行时切换"}
    env = {} if enabled else {"WEBKIT_DISABLE_COMPOSITING_MODE": "1"}
    return {"ok": True, "env": env, "requires_restart": True}


def wsl_available(platform_name: str | None = None, detector=None) -> dict:
    platform = _resolve_platform(platform_name)
    if platform != "win32":
        return {"available": False, "reason": "仅 Windows 支持 WSL"}
    if detector is None:
        import shutil

        detector = lambda: shutil.which("wsl.exe") is not None  # noqa: E731
    try:
        present = bool(detector())
    except Exception:  # noqa: BLE001
        present = False
    return {"available": present, "reason": None if present else "未检测到 wsl.exe"}


_keep_awake: KeepAwake | None = None


def apply(key: str, value) -> dict:
    """Apply a desktop-bound setting immediately (called from the bridge)."""
    global _keep_awake
    if key == "open_at_login":
        return set_autostart(bool(value))
    if key == "dock_visible":
        return set_dock_visible(bool(value))
    if key == "keep_awake":
        if _keep_awake is None:
            _keep_awake = KeepAwake()
        if value:
            return _keep_awake.start()
        _keep_awake.stop()
        return {"ok": True}
    if key == "gpu_rendering":
        return gpu_environment(bool(value))
    if key == "wsl_agents":
        return {"ok": False, "reason": "WSL Agent 支持尚未实现"}
    if key in {"session_terminal", "session_terminal_command"}:
        return {"ok": True}
    return {"ok": False, "reason": f"unknown desktop setting {key}"}


def stop_runtime() -> None:
    global _keep_awake
    if _keep_awake is not None:
        _keep_awake.stop()
        _keep_awake = None
