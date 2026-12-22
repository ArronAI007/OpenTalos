"""Supervisor restart, crash-loop and orphan cleanup (016 US5 T034)."""

from __future__ import annotations

import os
from pathlib import Path

from apps.desktop.config import DesktopConfig
from apps.desktop.supervisor import ServiceSupervisor, _pidfile


class FakeProcess:
    def __init__(self, command: list[str]) -> None:
        self.command = list(command)
        self.pid = 4242
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False
        self._wait_return: int | None = 0

    def poll(self):
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = 0 if self.returncode is None else self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        return self._wait_return if self.returncode is None else self.returncode


class FakeFactory:
    def __init__(self) -> None:
        self.processes: list[FakeProcess] = []

    def __call__(self, command, **kwargs):
        process = FakeProcess(list(command))
        self.processes.append(process)
        return process


def _config(tmp_path: Path) -> DesktopConfig:
    root = tmp_path
    next_bin = root / "apps" / "web" / "node_modules" / ".bin" / "next"
    next_bin.parent.mkdir(parents=True)
    next_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    next_bin.chmod(0o755)
    return DesktopConfig.from_env(root=root, env={"OPENTALOS_DESKTOP_WEB_MODE": "dev"})


def _alternating_health():
    state = {"calls": 0}

    def check(*_args):
        state["calls"] += 1
        return state["calls"] % 2 == 0

    return check


def _gateway_process(factory: FakeFactory) -> FakeProcess:
    for process in factory.processes:
        if "apps/gateway" in " ".join(process.command) or "gateway" in " ".join(process.command):
            return process
    raise AssertionError("gateway process not found")


def test_crashed_service_is_restarted(tmp_path: Path) -> None:
    factory = FakeFactory()
    supervisor = ServiceSupervisor(
        _config(tmp_path),
        process_factory=factory,
        health_check=_alternating_health(),
        identity_check=lambda _url: None,
        sleep=lambda _seconds: None,
        restart_limit=3,
    )
    supervisor.start()
    initial = len(factory.processes)
    gateway = _gateway_process(factory)
    gateway.returncode = 1
    outcomes = supervisor.poll_once()
    assert outcomes.get("gateway") == "restarted"
    assert len(factory.processes) == initial + 1
    assert supervisor.crash_state()["restarts"]["gateway"] == 1
    assert supervisor.crash_state()["crash_loop"].get("gateway") in (None, False)
    supervisor.stop()
    assert all(proc.terminated or proc.poll() is not None for proc in factory.processes)


def test_crash_loop_stops_restarting_and_reports(tmp_path: Path) -> None:
    factory = FakeFactory()
    supervisor = ServiceSupervisor(
        _config(tmp_path),
        process_factory=factory,
        health_check=_alternating_health(),
        identity_check=lambda _url: None,
        sleep=lambda _seconds: None,
        restart_limit=2,
        restart_window_seconds=300,
    )
    supervisor.start()
    outcomes: dict[str, str] = {}
    for _ in range(3):
        gateway = supervisor._services["gateway"].process
        gateway.returncode = 1
        outcomes = supervisor.poll_once()
    # third crash within the window hits the limit -> crash loop
    assert outcomes.get("gateway") == "crash_loop"
    assert supervisor.crash_state()["crash_loop"]["gateway"] is True
    assert supervisor.crash_state()["last_error"]["gateway"].startswith("process exited")
    count = len(factory.processes)
    outcomes = supervisor.poll_once()
    assert outcomes == {}
    assert len(factory.processes) == count
    supervisor.stop()


def test_stop_removes_pidfiles_and_leaves_no_orphans(tmp_path: Path) -> None:
    factory = FakeFactory()
    config = _config(tmp_path)
    supervisor = ServiceSupervisor(
        config,
        process_factory=factory,
        health_check=_alternating_health(),
        identity_check=lambda _url: None,
        sleep=lambda _seconds: None,
    )
    supervisor.start()
    names = [spec.name for spec in config.services() if spec.name in supervisor.managed_services]
    assert names and all(_pidfile(config.data_dir, name).exists() for name in names)
    supervisor.stop()
    assert not any(_pidfile(config.data_dir, name).exists() for name in names)
    assert all(proc.terminated or proc.killed for proc in factory.processes)
