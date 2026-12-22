"""Platform service manager files, commands and CLI (016 US5 T035)."""

from __future__ import annotations

import json
from pathlib import Path

from apps import cli
from release_platform import service_manager


class Result:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class Runner:
    def __init__(self, returncode: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.returncode = returncode

    def __call__(self, command):
        self.calls.append(list(command))
        return Result(self.returncode)


def test_capabilities_platform_matrix() -> None:
    assert service_manager.capabilities("darwin") == {
        "available": True,
        "manager": "launchd",
        "reason": None,
    }
    linux = service_manager.capabilities("linux")
    assert linux["available"] is True and linux["manager"] == "systemd-user"
    windows = service_manager.capabilities("win32")
    assert windows["available"] is False
    assert "macOS and Linux" in windows["reason"]


def test_launchd_install_writes_plist_and_bootstraps(tmp_path: Path) -> None:
    runner = Runner()
    result = service_manager.install(
        data_dir=tmp_path / "data",
        app_version="0.1.9",
        platform_name="darwin",
        home=tmp_path / "home",
        runner=runner,
    )
    assert result["ok"] is True
    plist = tmp_path / "home/Library/LaunchAgents/ai.opentalos.gateway.plist"
    assert plist.is_file()
    content = plist.read_text(encoding="utf-8")
    assert "ai.opentalos.gateway" in content
    assert "RunAtLoad" in content and "KeepAlive" in content
    assert "uvicorn" in content and str(tmp_path / "data") in content
    assert runner.calls[0][:2] == ["launchctl", "bootout"]
    assert runner.calls[1][:2] == ["launchctl", "bootstrap"]
    # idempotent reinstall overwrites the same file
    service_manager.install(
        data_dir=tmp_path / "data",
        platform_name="darwin",
        home=tmp_path / "home",
        runner=runner,
    )
    assert plist.is_file() and len(runner.calls) == 4


def test_systemd_install_writes_user_unit_and_enables(tmp_path: Path) -> None:
    runner = Runner()
    result = service_manager.install(
        data_dir=tmp_path / "data",
        platform_name="linux",
        home=tmp_path / "home",
        runner=runner,
    )
    assert result["ok"] is True
    unit = tmp_path / "home/.config/systemd/user/opentalos-gateway.service"
    assert unit.is_file()
    content = unit.read_text(encoding="utf-8")
    assert "ExecStart=" in content and "uvicorn" in content
    assert "Restart=on-failure" in content
    commands = [call[:3] for call in runner.calls]
    assert ["systemctl", "--user", "daemon-reload"] in commands
    assert any(
        call[:3] == ["systemctl", "--user", "enable"] and "--now" in call
        for call in runner.calls
    )


def test_status_running_and_unavailable(tmp_path: Path) -> None:
    service_manager.install(
        data_dir=tmp_path / "data",
        platform_name="linux",
        home=tmp_path / "home",
        runner=Runner(),
    )
    running = service_manager.status(
        platform_name="linux", home=tmp_path / "home", runner=Runner(0)
    )
    assert running["installed"] is True and running["running"] is True
    stopped = service_manager.status(
        platform_name="linux", home=tmp_path / "home", runner=Runner(3)
    )
    assert stopped["installed"] is True and stopped["running"] is False
    windows = service_manager.status(platform_name="win32", home=tmp_path / "home")
    assert windows["available"] is False
    assert windows["installed"] is False
    assert windows["last_error"]


def test_uninstall_and_start_stop_commands(tmp_path: Path) -> None:
    runner = Runner()
    service_manager.install(
        data_dir=tmp_path / "data", platform_name="linux", home=tmp_path / "home", runner=runner
    )
    assert service_manager.start(platform_name="linux", home=tmp_path / "home", runner=runner)["ok"]
    assert service_manager.stop(platform_name="linux", home=tmp_path / "home", runner=runner)["ok"]
    assert service_manager.uninstall(platform_name="linux", home=tmp_path / "home", runner=runner)["ok"]
    assert not (tmp_path / "home/.config/systemd/user/opentalos-gateway.service").exists()


def test_unsupported_platform_install_reports_reason(tmp_path: Path) -> None:
    result = service_manager.install(
        data_dir=tmp_path / "data", platform_name="win32", home=tmp_path / "home"
    )
    assert result["ok"] is False
    assert "macOS and Linux" in result["error"]


def test_cli_service_exit_codes(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        service_manager,
        "status",
        lambda: {
            "platform": "linux",
            "available": True,
            "installed": True,
            "running": False,
            "service_name": "opentalos-gateway",
            "last_error": "service is not active",
        },
    )
    assert cli.main(["service", "status", "--json"]) == 3
    payload = json.loads(capsys.readouterr().out)
    assert payload["installed"] is True

    monkeypatch.setattr(service_manager, "start", lambda: {"ok": True, "service_name": "x"})
    assert cli.main(["service", "start"]) == 0
    monkeypatch.setattr(service_manager, "install", lambda **_: {"ok": False, "error": "nope"})
    assert cli.main(["--data-dir", "/tmp/x", "service", "install"]) == 1
