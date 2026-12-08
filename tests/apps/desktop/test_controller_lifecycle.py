"""Lifecycle settings in the desktop controller (015 T029/T032)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from apps.desktop.controller import DesktopController
from apps.desktop.snapshot import AgentSnapshot
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore


class Window:
    def __init__(self) -> None:
        self.hidden = 0
        self.destroyed = 0
    def show(self) -> None: ...
    def hide(self) -> None: self.hidden += 1
    def destroy(self) -> None: self.destroyed += 1


class Tray:
    def __init__(self) -> None: self.stopped = 0
    def update_status(self, status) -> None: ...
    def stop(self) -> None: self.stopped += 1


class Supervisor:
    def __init__(self) -> None: self.stopped = 0
    def start(self) -> None: ...
    def stop(self) -> None: self.stopped += 1
    def status(self): return {"api": True, "gateway": True, "web": True}


def _controller(tmp_path: Path, **overrides) -> tuple[DesktopController, AppSettingsStore, Window, Tray]:
    config = SimpleNamespace(data_dir=tmp_path, web_url="http://127.0.0.1:3010", api_url="http://127.0.0.1:8400")
    settings = AppSettingsStore(ControlPlaneStore(tmp_path / "chat.db"))
    if overrides:
        settings.update(overrides)
    window, tray = Window(), Tray()
    controller = DesktopController(
        config, supervisor=Supervisor(), tray=tray,
        settings=settings, confirm_quit=lambda: True,
    )
    controller.attach_window(window)
    return controller, settings, window, tray


def test_quit_ask_false_hides_window(tmp_path: Path) -> None:
    controller, _, window, _ = _controller(tmp_path, quit_ask=False)
    assert controller.on_closing() is False
    assert window.hidden == 1
    assert window.destroyed == 0


def test_quit_ask_true_quits_when_confirmed(tmp_path: Path) -> None:
    controller, _, window, tray = _controller(tmp_path, quit_ask=True)
    controller.confirm_quit = lambda: True
    assert controller.on_closing() is True
    assert window.destroyed == 1
    assert tray.stopped == 1


def test_quit_ask_true_keeps_running_when_cancelled(tmp_path: Path) -> None:
    controller, _, window, _ = _controller(tmp_path, quit_ask=True)
    controller.confirm_quit = lambda: False
    assert controller.on_closing() is False
    assert window.destroyed == 0


def test_restore_agents_on_quit_restores_snapshot(tmp_path: Path) -> None:
    config_file = tmp_path / "agent.json"
    config_file.write_text('{"before": 1}')
    controller, _, _, _ = _controller(tmp_path, restore_agents_on_quit=True)
    controller.snapshot = AgentSnapshot(tmp_path / "data", {"agent": config_file})
    controller.snapshot.capture()
    config_file.write_text('{"after": 2}')
    controller.request_quit()
    assert config_file.read_text() == '{"before": 1}'


def test_no_restore_when_setting_disabled(tmp_path: Path) -> None:
    config_file = tmp_path / "agent.json"
    config_file.write_text('{"before": 1}')
    controller, _, _, _ = _controller(tmp_path, restore_agents_on_quit=False)
    controller.snapshot = AgentSnapshot(tmp_path / "data", {"agent": config_file})
    controller.snapshot.capture()
    config_file.write_text('{"after": 2}')
    controller.request_quit()
    assert config_file.read_text() == '{"after": 2}'


def test_lightweight_mode_slows_tray_refresh() -> None:
    from apps.desktop.tray import refresh_seconds
    assert refresh_seconds({"tray_refresh_minutes": 5, "lightweight_mode": True}) == 3600
    assert refresh_seconds({"tray_refresh_minutes": 5, "lightweight_mode": False}) == 300
