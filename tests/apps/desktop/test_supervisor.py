from dataclasses import replace
from pathlib import Path

import pytest

from apps.desktop.config import DesktopConfig
from apps.desktop.supervisor import (
    ServiceStartError,
    ServiceSupervisor,
    reap_stale_service,
    resolve_web_config,
)


class FakeProcess:
    def __init__(self, command: list[str]) -> None:
        self.command = command
        self.pid = 4242
        self.terminated = False
        self.killed = False
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = 0

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


class FakeProcessFactory:
    def __init__(self) -> None:
        self.calls = []
        self.processes: list[FakeProcess] = []

    def __call__(self, command, **kwargs):
        process = FakeProcess(list(command))
        self.processes.append(process)
        self.calls.append(kwargs)
        return process


def _config(tmp_path: Path) -> DesktopConfig:
    root = tmp_path
    next_bin = root / "apps" / "web" / "node_modules" / ".bin" / "next"
    next_bin.parent.mkdir(parents=True)
    next_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    next_bin.chmod(0o755)
    return DesktopConfig.from_env(root=root, env={"OPENTALOS_DESKTOP_WEB_MODE": "dev"})


def test_supervisor_reuses_healthy_services(tmp_path: Path) -> None:
    factory = FakeProcessFactory()
    supervisor = ServiceSupervisor(
        _config(tmp_path),
        process_factory=factory,
        health_check=lambda *_args: True,
        identity_check=lambda _url: None,
        sleep=lambda _seconds: None,
    )

    supervisor.start()

    assert factory.processes == []
    assert supervisor.managed_services == ()
    supervisor.stop()


def test_supervisor_starts_and_stops_api_then_web(tmp_path: Path) -> None:
    factory = FakeProcessFactory()
    health_calls = 0

    def health_check(*_args) -> bool:
        nonlocal health_calls
        health_calls += 1
        return health_calls % 2 == 0

    supervisor = ServiceSupervisor(
        _config(tmp_path),
        process_factory=factory,
        health_check=health_check,
        identity_check=lambda _url: None,
        sleep=lambda _seconds: None,
    )

    supervisor.start()

    assert [process.command[0].split("/")[-1] for process in factory.processes] == [
        "python",
        "python",
        "python",
        "python",
        "python",
        "python",
        "python",
        "next",
    ]
    assert "apps/api" in " ".join(factory.processes[0].command)
    assert "apps/gateway" in " ".join(factory.processes[1].command)
    assert "main:app" in " ".join(factory.processes[2].command)
    assert "agentrl" in " ".join(factory.processes[2].command)
    assert "capture_proxy" in " ".join(factory.processes[3].command)
    assert "workers.verl_worker" in " ".join(factory.processes[4].command)
    assert "workers.eval_worker" in " ".join(factory.processes[5].command)
    assert "agenteval.service:app" in " ".join(factory.processes[6].command)
    assert "dev" in factory.processes[7].command
    assert supervisor.managed_services == (
        "api",
        "gateway",
        "agentrl",
        "agentrl-capture-proxy",
        "agentrl-verl-worker",
        "agentrl-eval-worker",
        "agenteval",
        "web",
    )

    supervisor.stop()

    assert all(process.terminated for process in factory.processes)


def test_supervisor_status_reports_process_health(tmp_path: Path) -> None:
    supervisor = ServiceSupervisor(
        _config(tmp_path),
        process_factory=FakeProcessFactory(),
        health_check=lambda url, _expect_json: url.endswith("/health"),
        identity_check=lambda _url: None,
        sleep=lambda _seconds: None,
    )

    status = supervisor.status()

    assert status["api"] is True
    assert status["gateway"] is True
    assert status["agentrl"] is True
    assert status["agentrl-capture-proxy"] is True
    assert status["agentrl-verl-worker"] is True
    assert status["agentrl-eval-worker"] is True
    assert status["agenteval"] is True
    assert status["web"] is False


def _versioned_config(tmp_path: Path, version: str) -> DesktopConfig:
    runtime = tmp_path / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime / "version.json").write_text(
        f'{{"version": "{version}", "build_number": "938"}}',
        encoding="utf-8",
    )
    config = _config(tmp_path)
    return replace(config, version=version)


def test_supervisor_rejects_a_listener_from_another_build(tmp_path: Path) -> None:
    # Leftover web server from a previous install still answers the port.
    supervisor = ServiceSupervisor(
        _versioned_config(tmp_path, "0.9.38"),
        process_factory=FakeProcessFactory(),
        health_check=lambda *_args: True,
        identity_check=lambda _url: {"version": "0.9.36"},
        sleep=lambda _seconds: None,
    )

    with pytest.raises(ServiceStartError) as error:
        supervisor.start()

    message = str(error.value)
    assert "served by OpenTalos 0.9.36" in message
    assert "this app is 0.9.38" in message


def test_supervisor_reuses_a_listener_from_the_same_build(tmp_path: Path) -> None:
    factory = FakeProcessFactory()
    supervisor = ServiceSupervisor(
        _versioned_config(tmp_path, "0.9.38"),
        process_factory=factory,
        health_check=lambda *_args: True,
        identity_check=lambda _url: {"version": "0.9.38"},
        sleep=lambda _seconds: None,
    )

    supervisor.start()

    assert factory.processes == []
    assert supervisor.managed_services == ()


def test_resolve_web_config_moves_off_a_stale_listener(tmp_path: Path) -> None:
    config = _versioned_config(tmp_path, "0.9.39")

    resolved = resolve_web_config(
        config,
        identity_check=lambda _url: {"version": "0.9.36"},
        assets_match=lambda _url, _root: True,
        port_is_free=lambda _host, port: port == 3012,
    )

    assert resolved.web_port == 3012
    assert resolved.web_url == "http://127.0.0.1:3012"
    # The API/gateway/eval ports are untouched.
    assert resolved.api_port == config.api_port
    assert resolved.agent_eval_port == config.agent_eval_port


def test_resolve_web_config_keeps_a_listener_from_the_same_build(
    tmp_path: Path,
) -> None:
    config = _versioned_config(tmp_path, "0.9.39")

    resolved = resolve_web_config(
        config,
        identity_check=lambda _url: {"version": "0.9.39"},
        assets_match=lambda _url, _root: True,
        port_is_free=lambda _host, _port: True,
    )

    assert resolved.web_port == config.web_port


def test_resolve_web_config_ignores_a_source_checkout(tmp_path: Path) -> None:
    config = _config(tmp_path)

    resolved = resolve_web_config(
        config,
        identity_check=lambda _url: {"version": "0.9.36"},
        assets_match=lambda _url, _root: True,
        port_is_free=lambda _host, _port: True,
    )

    assert resolved.web_port == config.web_port


def test_resolve_web_config_reports_when_no_port_is_free(tmp_path: Path) -> None:
    config = _versioned_config(tmp_path, "0.9.39")

    with pytest.raises(ServiceStartError):
        resolve_web_config(
            config,
            identity_check=lambda _url: {"version": "0.9.36"},
            assets_match=lambda _url, _root: True,
            port_is_free=lambda _host, _port: False,
        )


def test_resolve_web_config_moves_off_assets_this_build_does_not_ship(
    tmp_path: Path,
) -> None:
    # A replaced install can leave a server behind that reports no version; the
    # chunk names it serves give it away.
    config = _versioned_config(tmp_path, "0.9.41")

    resolved = resolve_web_config(
        config,
        identity_check=lambda _url: None,
        assets_match=lambda _url, _root: False,
        port_is_free=lambda _host, port: port == 3011,
    )

    assert resolved.web_port == 3011


def test_resolve_web_config_keeps_a_matching_listener(tmp_path: Path) -> None:
    config = _versioned_config(tmp_path, "0.9.41")

    resolved = resolve_web_config(
        config,
        identity_check=lambda _url: None,
        assets_match=lambda _url, _root: True,
        port_is_free=lambda _host, _port: True,
    )

    assert resolved.web_port == config.web_port


def test_reap_stale_service_terminates_a_recorded_leftover(tmp_path: Path) -> None:
    import subprocess
    import sys
    import time

    leftover = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"]
    )
    try:
        run_dir = tmp_path / "run"
        run_dir.mkdir(parents=True)
        (run_dir / "web.pid").write_text(str(leftover.pid), encoding="utf-8")

        reaped = reap_stale_service(tmp_path, "web")

        assert reaped == leftover.pid
        deadline = time.time() + 5
        while time.time() < deadline and leftover.poll() is None:
            time.sleep(0.05)
        assert leftover.poll() is not None
        assert not (run_dir / "web.pid").exists()
    finally:
        if leftover.poll() is None:
            leftover.kill()


def test_reap_stale_service_ignores_a_reused_pid(tmp_path: Path) -> None:
    # launchd is alive but is not one of our services.
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True)
    (run_dir / "web.pid").write_text("1", encoding="utf-8")

    assert reap_stale_service(tmp_path, "web") is None
    assert not (run_dir / "web.pid").exists()


def test_reap_stale_service_tolerates_missing_and_broken_pidfiles(
    tmp_path: Path,
) -> None:
    assert reap_stale_service(tmp_path, "web") is None

    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True)
    (run_dir / "api.pid").write_text("not-a-pid", encoding="utf-8")

    assert reap_stale_service(tmp_path, "api") is None
    assert not (run_dir / "api.pid").exists()
