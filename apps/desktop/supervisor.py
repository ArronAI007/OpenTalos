"""Lifecycle management for the desktop app's local API and web services."""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO, Protocol

from apps.desktop.config import DesktopConfig, ServiceSpec


class ProcessLike(Protocol):
    pid: int

    def poll(self) -> int | None: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...

    def wait(self, timeout: float | None = None) -> int | None: ...


ProcessFactory = Callable[..., ProcessLike]
HealthCheck = Callable[[str, bool], bool]
IdentityCheck = Callable[[str], "dict[str, object] | None"]
PortCheck = Callable[[str, int], bool]
AssetsMatch = Callable[[str, Path], "bool | None"]

# How many ports to scan when the configured web port is held by another build.
WEB_PORT_SCAN_LIMIT = 20


class ServiceStartError(RuntimeError):
    """Raised when a supervised service exits or misses its startup deadline."""


@dataclass
class _Managed:
    process: ProcessLike
    log: IO[str]


class ServiceSupervisor:
    """Start, health-check, and stop the local services used by the desktop shell."""

    def __init__(
        self,
        config: DesktopConfig,
        *,
        process_factory: ProcessFactory = subprocess.Popen,
        health_check: HealthCheck | None = None,
        identity_check: IdentityCheck | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        restart_limit: int = 3,
        restart_window_seconds: int = 300,
        restart_backoff: tuple[float, ...] = (0.5, 1.0, 2.0),
    ) -> None:
        self.config = config
        self._process_factory = process_factory
        self._health_check = health_check or _http_health
        self._identity_check = identity_check or _http_identity
        self._sleep = sleep
        self._clock = clock
        self._services: dict[str, _Managed] = {}
        self.restart_limit = max(1, int(restart_limit))
        self.restart_window_seconds = max(1, int(restart_window_seconds))
        self._restart_backoff = restart_backoff
        self._restart_times: dict[str, list[float]] = {}
        self._restarts: dict[str, int] = {}
        self._crash_loop: dict[str, bool] = {}
        self._last_error: dict[str, str | None] = {}
        self._stopping = False
        self._monitor_thread: threading.Thread | None = None

    @property
    def managed_services(self) -> tuple[str, ...]:
        return tuple(self._services)

    def start(self) -> None:
        """Start missing services in API-then-web order and wait for health."""

        for spec in self.config.services():
            # A service this app started in an earlier session may still hold
            # its port after a force quit; clean it up before probing.
            reap_stale_service(self.config.data_dir, spec.name)
            if self._health_check(spec.health_url, spec.expect_json):
                served = self._stale_identity(spec)
                if served is None:
                    continue
                raise ServiceStartError(
                    f"{spec.name} port {_port_of(spec.health_url)} is served by"
                    f" OpenTalos {served}, but this app is {self.config.version}."
                    " A previous install is probably still running; quit it"
                    " (or stop the process on that port) and start OpenTalos"
                    " again."
                )
            try:
                self._start_one(spec)
            except Exception:
                self.stop()
                raise

    def _stale_identity(self, spec: ServiceSpec) -> str | None:
        """Version of the process answering the port when it is not our build."""
        expected = (self.config.version or "").strip()
        if not spec.identity_url or not expected:
            return None
        payload = self._identity_check(spec.identity_url)
        if not isinstance(payload, dict):
            # Unreachable or unknown identity (source checkouts): keep the
            # previous permissive behaviour instead of blocking startup.
            return None
        served = str(payload.get("version") or "").strip()
        if not served or served == expected:
            return None
        return served

    def start_monitor(self, interval: float = 1.0) -> None:
        """Poll managed processes in the background and restart crashes (FR-024)."""
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            return

        def loop() -> None:
            while not self._stopping:
                try:
                    self.poll_once()
                except Exception as error:  # noqa: BLE001 - monitor must survive
                    self._last_error["monitor"] = str(error)
                time.sleep(interval)

        self._monitor_thread = threading.Thread(target=loop, daemon=True)
        self._monitor_thread.start()

    def _log_event(self, message: str) -> None:
        try:
            log_dir = self.config.data_dir / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
            with (log_dir / "supervisor.log").open("a", encoding="utf-8") as handle:
                handle.write(f"{stamp} {message}\n")
        except OSError:
            pass

    def poll_once(self) -> dict[str, str]:
        """Restart exited services, or stop after a crash loop (FR-025)."""
        outcomes: dict[str, str] = {}
        specs = {spec.name: spec for spec in self.config.services()}
        for name, managed in tuple(self._services.items()):
            return_code = managed.process.poll()
            if return_code is None:
                continue
            self._last_error[name] = f"process exited with code {return_code}"
            if self._crash_loop.get(name):
                outcomes[name] = "crash_loop"
                continue
            now = self._clock()
            timestamps = [
                stamp
                for stamp in self._restart_times.get(name, [])
                if now - stamp <= self.restart_window_seconds
            ]
            if len(timestamps) >= self.restart_limit:
                self._crash_loop[name] = True
                self._restart_times[name] = timestamps
                managed.log.close()
                _remove_pidfile(self.config.data_dir, name)
                self._services.pop(name, None)
                self._log_event(f"{name} crash loop detected; restarting stopped")
                outcomes[name] = "crash_loop"
                continue
            timestamps.append(now)
            self._restart_times[name] = timestamps
            self._restarts[name] = self._restarts.get(name, 0) + 1
            attempts = self._restarts[name] - 1
            backoff = self._restart_backoff[
                min(attempts, len(self._restart_backoff) - 1)
            ]
            self._sleep(backoff)
            managed.log.close()
            _remove_pidfile(self.config.data_dir, name)
            self._services.pop(name, None)
            spec = specs.get(name)
            if spec is None:
                outcomes[name] = "stopped"
                continue
            self._log_event(f"restarting {name} after exit code {return_code}")
            try:
                self._start_one(spec)
                outcomes[name] = "restarted"
            except Exception as error:  # noqa: BLE001
                self._last_error[name] = f"restart failed: {error}"
                self._log_event(f"{name} restart failed: {error}")
                outcomes[name] = "restart_failed"
        return outcomes

    def stop(self) -> None:
        """Terminate only processes started by this supervisor."""

        self._stopping = True
        thread = self._monitor_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._monitor_thread = None
        for name, managed in reversed(tuple(self._services.items())):
            process = managed.process
            if process.poll() is None:
                _terminate_process(process)
                try:
                    process.wait(timeout=5)
                except Exception:
                    _kill_process(process)
                    process.wait(timeout=5)
            managed.log.close()
            _remove_pidfile(self.config.data_dir, name)
        self._services.clear()

    def status(self) -> dict[str, bool]:
        status: dict[str, bool] = {
            spec.name: self._health_check(spec.health_url, spec.expect_json)
            for spec in self.config.services()
        }
        status["restarts"] = dict(self._restarts)  # type: ignore[assignment]
        status["crash_loop"] = dict(self._crash_loop)  # type: ignore[assignment]
        status["last_error"] = dict(self._last_error)  # type: ignore[assignment]
        return status

    def crash_state(self) -> dict[str, object]:
        return {
            "restarts": dict(self._restarts),
            "crash_loop": dict(self._crash_loop),
            "last_error": dict(self._last_error),
        }

    def _start_one(self, spec: ServiceSpec) -> None:
        log_dir = self.config.data_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"desktop-{spec.name}.log"
        log = log_path.open("a", encoding="utf-8")
        kwargs: dict[str, object] = {
            "cwd": spec.cwd,
            "env": spec.environment,
            "stdout": log,
            "stderr": subprocess.STDOUT,
        }
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        try:
            process = self._process_factory(list(spec.command), **kwargs)
        except Exception:
            log.close()
            raise
        self._services[spec.name] = _Managed(process=process, log=log)
        _write_pidfile(self.config.data_dir, spec.name, process.pid)
        self._wait_until_healthy(spec, process)

    def _wait_until_healthy(self, spec: ServiceSpec, process: ProcessLike) -> None:
        deadline = self._clock() + spec.startup_timeout
        while self._clock() < deadline:
            if self._health_check(spec.health_url, spec.expect_json):
                return
            return_code = process.poll()
            if return_code is not None:
                raise ServiceStartError(
                    f"{spec.name} exited during startup with code {return_code}"
                )
            self._sleep(0.25)
        raise ServiceStartError(
            f"{spec.name} did not become healthy within {spec.startup_timeout:.0f}s"
        )


def _http_health(url: str, expect_json: bool) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            if not 200 <= response.status < 400:
                return False
            if not expect_json:
                return True
            payload = json.loads(response.read().decode("utf-8"))
            return payload.get("status") == "ok"
    except (OSError, ValueError, urllib.error.URLError):
        return False


def _http_identity(url: str) -> dict[str, object] | None:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            if not 200 <= response.status < 400:
                return None
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return payload if isinstance(payload, dict) else None


def resolve_web_config(
    config: DesktopConfig,
    *,
    identity_check: IdentityCheck | None = None,
    assets_match: AssetsMatch | None = None,
    port_is_free: PortCheck | None = None,
) -> DesktopConfig:
    """Move the web service off a port still held by another build.

    Upgrading in place can leave the previous build's bundled server listening.
    Reusing it silently renders the old UI, so the app takes the next free port
    instead of showing stale screens.
    """
    expected = (config.version or "").strip()
    if not expected:
        # Source checkout: the running dev server carries no version identity.
        return config
    probe = identity_check or _http_identity
    payload = probe(f"{config.web_url}/api/version")
    served = (
        str(payload.get("version") or "").strip()
        if isinstance(payload, dict)
        else ""
    )
    stale = bool(served) and served != expected
    if not stale and (assets_match or _served_assets_match)(
        config.web_url, _static_root(config)
    ) is False:
        # The listener answers with chunk names this build does not ship, e.g. a
        # server left behind by a replaced install that reports no version.
        stale = True
    if not stale:
        return config
    is_free = port_is_free or _port_is_free
    for offset in range(1, WEB_PORT_SCAN_LIMIT + 1):
        candidate = config.web_port + offset
        if candidate > 65535:
            break
        if is_free(config.host, candidate):
            served_label = served or "an older build"
            print(
                f"OpenTalos: port {config.web_port} is served by {served_label};"
                f" using {candidate} for this build ({expected}).",
                file=sys.stderr,
            )
            return replace(config, web_port=candidate)
    raise ServiceStartError(
        f"web port {config.web_port} is served by {served or 'another build'} and"
        f" no free port was found in the next {WEB_PORT_SCAN_LIMIT}; stop the"
        " previous install and start OpenTalos again."
    )


def _static_root(config: DesktopConfig) -> Path:
    if config.frozen:
        return config.resource_root / "runtime" / "web" / "apps" / "web" / ".next" / "static"
    return config.root / "apps" / "web" / ".next" / "static"


def _served_assets_match(web_url: str, static_root: Path) -> bool | None:
    """Whether every asset the served page references exists in this build.

    A listener left behind by another build answers with chunk and stylesheet
    names this build does not ship. Returns None when the check cannot decide
    (no HTML, no asset references).
    """
    try:
        with urllib.request.urlopen(web_url, timeout=3) as response:
            html = response.read().decode("utf-8", errors="replace")
    except (OSError, ValueError, urllib.error.URLError):
        return None
    references = re.findall(r"""/_next/static/([^"'\s>]+?\.(?:js|css))""", html)
    if not references:
        return None
    return all((static_root / relative).is_file() for relative in set(references))


def _port_is_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def _port_of(url: str) -> int | None:
    return urllib.parse.urlsplit(url).port


def _pidfile(data_dir: Path, name: str) -> Path:
    return data_dir / "run" / f"{name}.pid"


def _write_pidfile(data_dir: Path, name: str, pid: int) -> None:
    path = _pidfile(data_dir, name)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(pid), encoding="utf-8")
    except OSError:
        return


def _remove_pidfile(data_dir: Path, name: str) -> None:
    try:
        _pidfile(data_dir, name).unlink(missing_ok=True)
    except OSError:
        return


def bind_stale_port_pid(port: int) -> int | None:
    """PID listening on a TCP port, when the platform can report it."""
    if os.name == "nt" or not port:
        return None
    try:
        result = subprocess.run(
            ["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    for line in result.stdout.split():
        if line.strip().isdigit():
            return int(line)
    return None


def _is_our_service_pid(pid: int) -> bool:
    """Refuse to kill a pid that was reused by something unrelated."""
    if os.name == "nt":
        return False
    if pid == os.getpid():
        return False
    try:
        result = subprocess.run(
            ["ps", "-o", "command=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    command = result.stdout.strip()
    if not command:
        return False
    markers = ("OpenTalos", "next-server", "server.js", "node", "python", "uvicorn")
    return any(marker in command for marker in markers)


def _signal_recorded_pid(pid: int, sig: int) -> None:
    """Signal a recorded pid, and its group only when it leads its own group.

    Services are spawned with ``start_new_session``, so their group id equals
    their pid; anything else means we must not signal the wider group.
    """
    if os.name != "nt" and os.getpgid(pid) == pid:
        os.killpg(pid, sig)
        return
    os.kill(pid, sig)


def reap_stale_services(config: DesktopConfig) -> list[int]:
    """Reap every recorded leftover before ports are probed."""
    reaped: list[int] = []
    for spec in config.services():
        pid = reap_stale_service(config.data_dir, spec.name)
        if pid is not None:
            reaped.append(pid)
    return reaped


def reap_stale_service(data_dir: Path, name: str) -> int | None:
    """Terminate a service this app left running in an earlier session.

    Force-quitting the shell can orphan the bundled Node server, which then
    holds the port and makes the next start reuse an old build. Only pids this
    app recorded are touched, and only when their command line still looks like
    one of our services.
    """
    path = _pidfile(data_dir, name)
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        _remove_pidfile(data_dir, name)
        return None
    if not _is_our_service_pid(pid):
        _remove_pidfile(data_dir, name)
        return None
    try:
        _signal_recorded_pid(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        _remove_pidfile(data_dir, name)
        return None
    for _ in range(40):
        time.sleep(0.05)
        if not _is_our_service_pid(pid):
            break
    else:
        try:
            _signal_recorded_pid(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    _remove_pidfile(data_dir, name)
    return pid


def _terminate_process(process: ProcessLike) -> None:
    if os.name != "nt" and isinstance(process, subprocess.Popen):
        try:
            os.killpg(process.pid, signal.SIGTERM)
            return
        except ProcessLookupError:
            return
        except OSError:
            pass
    process.terminate()


def _kill_process(process: ProcessLike) -> None:
    if os.name != "nt" and isinstance(process, subprocess.Popen):
        try:
            os.killpg(process.pid, signal.SIGKILL)
            return
        except ProcessLookupError:
            return
        except OSError:
            pass
    process.kill()
