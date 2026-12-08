"""Autostart, dock, keep-awake, terminal and platform gates (015 T027/T028)."""

from __future__ import annotations

import json
import shlex
from pathlib import Path

from apps.desktop import platform_actions as pa


def test_macos_autostart_writes_and_removes_launch_agent(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    home = tmp_path / "home"
    result = pa.set_autostart(
        True, platform_name="darwin", home=home,
        app_command=["/Applications/OpenTalos.app/Contents/MacOS/OpenTalos"],
        run=calls.append,
    )
    plist = home / "Library" / "LaunchAgents" / "ai.opentalos.desktop.plist"
    assert result["ok"] is True
    assert plist.is_file()
    content = plist.read_text()
    assert "ai.opentalos.desktop" in content
    assert "OpenTalos.app" in content
    assert pa.set_autostart(True, platform_name="darwin", home=home,
                            app_command=["x"], run=calls.append)["ok"] is True
    removed = pa.set_autostart(False, platform_name="darwin", home=home, run=calls.append)
    assert removed["ok"] is True
    assert not plist.exists()


def test_linux_autostart_desktop_file(tmp_path: Path) -> None:
    home = tmp_path / "home"
    pa.set_autostart(True, platform_name="linux", home=home, app_command=["/opt/opentalos"])
    desktop = home / ".config" / "autostart" / "opentalos.desktop"
    assert desktop.is_file()
    assert "Exec=/opt/opentalos" in desktop.read_text()
    pa.set_autostart(False, platform_name="linux", home=home)
    assert not desktop.exists()


def test_windows_autostart_uses_injected_registry(tmp_path: Path) -> None:
    class Key:
        def __enter__(self): return self
        def __exit__(self, *args): return False

    class Registry:
        HKEY_CURRENT_USER = "HKCU"
        REG_SZ = 1
        def __init__(self): self.key = Key(); self.deleted: list[str] = []
        def OpenKey(self, root, path): return self.key
        def CreateKey(self, root, path): return self.key
        def DeleteValue(self, key, name): self.deleted.append(name)
        def SetValueEx(self, key, name, reserved, kind, value): self.written = (key, name, value)

    registry = Registry()
    assert pa.set_autostart(True, platform_name="win32", registry=registry,
                            app_command=[r"C:\OpenTalos\OpenTalos.exe"])["ok"] is True
    assert registry.written[2] == r"C:\OpenTalos\OpenTalos.exe"
    assert pa.set_autostart(False, platform_name="win32", registry=registry)["ok"] is True
    assert registry.deleted == ["OpenTalos"]


def test_dock_toggle_is_macos_only() -> None:
    calls: list[int] = []
    class AppKit:
        def setActivationPolicy(self, policy): calls.append(policy)
    assert pa.set_dock_visible(False, platform_name="darwin", appkit=AppKit())["ok"] is True
    assert calls == [1]
    assert pa.set_dock_visible(True, platform_name="darwin", appkit=AppKit())["ok"] is True
    assert calls == [1, 0]
    assert pa.set_dock_visible(False, platform_name="linux")["ok"] is False


def test_keep_awake_starts_and_stops_a_helper() -> None:
    spawned: list[list[str]] = []
    class Process:
        def __init__(self): self.terminated = False
        def terminate(self): self.terminated = True
    process = Process()
    keeper = pa.KeepAwake(platform_name="darwin", spawn=lambda cmd: (spawned.append(cmd), process)[1])
    assert keeper.start()["ok"] is True
    assert "caffeinate" in spawned[0][0]
    keeper.stop()
    assert process.terminated is True


def test_terminal_commands_handle_spaces() -> None:
    path = "/tmp/My Projects/demo"
    assert pa.terminal_command(path, {"session_terminal": "system"}, "darwin") == [
        "open", "-a", "Terminal", path
    ]
    custom = pa.terminal_command(
        path, {"session_terminal": "custom", "session_terminal_command": "kitty --single-instance"}, "linux"
    )
    assert custom == ["kitty", "--single-instance", path]
    assert shlex.join(custom).endswith("'/tmp/My Projects/demo'")
    assert pa.terminal_command(path, {"session_terminal": "gnome"}, "linux")[0] == "gnome-terminal"
    assert pa.terminal_command(path, {"session_terminal": "wt"}, "win32")[0] == "wt"


def test_gpu_and_wsl_are_platform_gated() -> None:
    assert pa.gpu_environment(True, "linux")["ok"] is True
    assert pa.gpu_environment(True, "darwin")["ok"] is False
    assert pa.wsl_available("win32", detector=lambda: True)["available"] is True
    assert pa.wsl_available("darwin")["available"] is False


def test_frozen_autostart_uses_single_executable(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OPENTALOS_FROZEN", "1")
    home = tmp_path / "home"
    pa.set_autostart(True, platform_name="darwin", home=home)
    plist = (home / "Library" / "LaunchAgents" / "ai.opentalos.desktop.plist").read_text()
    assert "-m" not in plist
    assert pa.default_app_command() == [__import__("sys").executable]


def test_wsl_toggle_reports_unimplemented() -> None:
    assert pa.apply("wsl_agents", True)["ok"] is False


def test_web_environment_only_touches_linux_gpu_off() -> None:
    assert pa.web_environment({"gpu_rendering": False}, "linux") == {
        "WEBKIT_DISABLE_COMPOSITING_MODE": "1"
    }
    assert pa.web_environment({"gpu_rendering": True}, "linux") == {}
    assert pa.web_environment({"gpu_rendering": False}, "darwin") == {}
