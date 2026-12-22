"""Native background service management for the local gateway (016 US5).

macOS uses a per-user launchd agent; Linux uses a systemd user unit. Other
platforms report unavailable with a reason instead of pretending to install.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SERVICE_NAME = "opentalos-gateway"
LAUNCHD_LABEL = "ai.opentalos.gateway"
DEFAULT_PORT = 3421
_UNSUPPORTED_REASON = (
    "system service mode is only supported on macOS and Linux (launchd/systemd)"
)
_STATUS_CACHE_TTL_SECONDS = 5.0
_status_cache: dict[tuple[str, str | None], tuple[float, dict[str, Any]]] = {}


class ServiceManagerError(RuntimeError):
    """Raised when the platform service manager command fails."""


def capabilities(platform_name: str | None = None) -> dict[str, Any]:
    platform_name = platform_name or sys.platform
    if platform_name == "darwin":
        return {"available": True, "manager": "launchd", "reason": None}
    if platform_name.startswith("linux"):
        return {"available": True, "manager": "systemd-user", "reason": None}
    return {"available": False, "manager": None, "reason": _UNSUPPORTED_REASON}


def _paths(platform_name: str, home: Path | None = None) -> tuple[Path, Path | None]:
    base = home or Path.home()
    if platform_name == "darwin":
        return base / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist", None
    unit_dir = base / ".config" / "systemd" / "user"
    return unit_dir / f"{SERVICE_NAME}.service", unit_dir


def _program(data_dir: Path, port: int) -> tuple[list[str], dict[str, str]]:
    root = Path(__file__).resolve().parents[2]
    gateway_dir = root / "apps" / "gateway"
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "main:app",
        "--app-dir",
        str(gateway_dir),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    environment = {
        "PYTHONPATH": str(root / "packages"),
        "OPENTALOS_DATA_DIR": str(data_dir),
        "OPENTALOS_RESOURCE_ROOT": str(root),
    }
    return command, environment


def _plist_content(command: list[str], environment: dict[str, str]) -> str:
    def escape(value: str) -> str:
        return (
            value.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )

    args = "".join(f"    <string>{escape(arg)}</string>\n" for arg in command)
    env = "".join(
        f"    <key>{escape(key)}</key>\n    <string>{escape(value)}</string>\n"
        for key, value in sorted(environment.items())
    )
    log_dir = Path(environment.get("OPENTALOS_DATA_DIR", ".")).expanduser() / "logs"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n<dict>\n'
        f"  <key>Label</key>\n  <string>{LAUNCHD_LABEL}</string>\n"
        f"  <key>ProgramArguments</key>\n  <array>\n{args}  </array>\n"
        f"  <key>EnvironmentVariables</key>\n  <dict>\n{env}  </dict>\n"
        "  <key>RunAtLoad</key>\n  <true/>\n"
        "  <key>KeepAlive</key>\n  <true/>\n"
        f"  <key>StandardOutPath</key>\n  <string>{escape(str(log_dir / 'gateway.log'))}</string>\n"
        f"  <key>StandardErrorPath</key>\n  <string>{escape(str(log_dir / 'gateway.err.log'))}</string>\n"
        "</dict>\n</plist>\n"
    )


def _systemd_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"' if any(ch.isspace() for ch in value) or not value else escaped


def _systemd_content(command: list[str], environment: dict[str, str]) -> str:
    env_args = " ".join(
        f"{_systemd_quote(key)}={_systemd_quote(value)}"
        for key, value in sorted(environment.items())
    )
    exec_start = " ".join(_systemd_quote(part) for part in command)
    return (
        "[Unit]\n"
        "Description=OpenTalos local gateway\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"Environment={env_args}\n"
        f"ExecStart={exec_start}\n"
        "Restart=on-failure\n"
        "RestartSec=2\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _run(runner, command: list[str]):
    try:
        return runner(command)
    except Exception as error:  # noqa: BLE001
        raise ServiceManagerError(f"service manager command failed: {error}") from error


def _checked(runner, command: list[str]) -> None:
    result = _run(runner, command)
    returncode = getattr(result, "returncode", 0)
    if returncode:
        output = (getattr(result, "stderr", "") or getattr(result, "stdout", "") or "").strip()
        raise ServiceManagerError(
            f"{' '.join(command)} failed with code {returncode}: {output[:200]}"
        )


def _platform_or_error(platform_name: str | None) -> tuple[str, dict[str, Any]]:
    name = platform_name or sys.platform
    caps = capabilities(name)
    if not caps["available"]:
        return name, caps
    return name, caps


def _installed(platform_name: str, home: Path | None) -> tuple[bool, Path]:
    unit_path, _ = _paths(platform_name, home)
    return unit_path.is_file(), unit_path


def install(
    *,
    data_dir: Path,
    app_version: str = "dev",
    platform_name: str | None = None,
    port: int = DEFAULT_PORT,
    home: Path | None = None,
    runner=None,
) -> dict[str, Any]:
    name = platform_name or sys.platform
    caps = capabilities(name)
    if not caps["available"]:
        return {"ok": False, "error": caps["reason"]}
    runner = runner or subprocess.run
    command, environment = _program(Path(data_dir), port)
    unit_path, unit_dir = _paths(name, home)
    unit_path.parent.mkdir(parents=True, exist_ok=True)
    if name == "darwin":
        unit_path.write_text(_plist_content(command, environment), encoding="utf-8")
        unit_path.chmod(0o644)
        uid = os.getuid()
        # Best-effort bootout keeps repeated installs idempotent.
        _run(runner, ["launchctl", "bootout", f"gui/{uid}/{LAUNCHD_LABEL}"])
        _checked(runner, ["launchctl", "bootstrap", f"gui/{uid}", str(unit_path)])
    else:
        unit_path.write_text(_systemd_content(command, environment), encoding="utf-8")
        unit_path.chmod(0o644)
        _checked(runner, ["systemctl", "--user", "daemon-reload"])
        _checked(runner, ["systemctl", "--user", "enable", "--now", f"{SERVICE_NAME}.service"])
    return {
        "ok": True,
        "service_name": SERVICE_NAME,
        "unit_path": str(unit_path),
        "version": app_version,
    }


def uninstall(
    *, platform_name: str | None = None, home: Path | None = None, runner=None
) -> dict[str, Any]:
    name = platform_name or sys.platform
    caps = capabilities(name)
    if not caps["available"]:
        return {"ok": False, "error": caps["reason"]}
    runner = runner or subprocess.run
    exists, unit_path = _installed(name, home)
    if not exists:
        return {"ok": True, "service_name": SERVICE_NAME, "unit_path": str(unit_path)}
    if name == "darwin":
        uid = os.getuid()
        _run(runner, ["launchctl", "bootout", f"gui/{uid}/{LAUNCHD_LABEL}"])
        unit_path.unlink(missing_ok=True)
    else:
        _run(runner, ["systemctl", "--user", "disable", "--now", f"{SERVICE_NAME}.service"])
        unit_path.unlink(missing_ok=True)
        _run(runner, ["systemctl", "--user", "daemon-reload"])
    return {"ok": True, "service_name": SERVICE_NAME, "unit_path": str(unit_path)}


def start(*, platform_name: str | None = None, home: Path | None = None, runner=None) -> dict[str, Any]:
    name = platform_name or sys.platform
    caps = capabilities(name)
    if not caps["available"]:
        return {"ok": False, "error": caps["reason"]}
    runner = runner or subprocess.run
    exists, _ = _installed(name, home)
    if not exists:
        return {"ok": False, "error": "service is not installed"}
    if name == "darwin":
        _checked(runner, ["launchctl", "kickstart", f"gui/{os.getuid()}/{LAUNCHD_LABEL}"])
    else:
        _checked(runner, ["systemctl", "--user", "start", f"{SERVICE_NAME}.service"])
    return {"ok": True, "service_name": SERVICE_NAME}


def stop(*, platform_name: str | None = None, home: Path | None = None, runner=None) -> dict[str, Any]:
    name = platform_name or sys.platform
    caps = capabilities(name)
    if not caps["available"]:
        return {"ok": False, "error": caps["reason"]}
    runner = runner or subprocess.run
    exists, _ = _installed(name, home)
    if not exists:
        return {"ok": False, "error": "service is not installed"}
    if name == "darwin":
        _checked(runner, ["launchctl", "bootout", f"gui/{os.getuid()}/{LAUNCHD_LABEL}"])
    else:
        _checked(runner, ["systemctl", "--user", "stop", f"{SERVICE_NAME}.service"])
    return {"ok": True, "service_name": SERVICE_NAME}


def status(
    *,
    platform_name: str | None = None,
    home: Path | None = None,
    runner=None,
    app_version: str | None = None,
    use_cache: bool = False,
) -> dict[str, Any]:
    name = platform_name or sys.platform
    cache_key = (name, str(home) if home else None)
    if use_cache:
        cached = _status_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < _STATUS_CACHE_TTL_SECONDS:
            return dict(cached[1])
    caps = capabilities(name)
    exists, unit_path = _installed(name, home)
    if not caps["available"]:
        return {
            "platform": name,
            "available": False,
            "installed": False,
            "running": False,
            "service_name": SERVICE_NAME,
            "unit_path": None,
            "version": app_version,
            "last_error": caps["reason"],
        }
    runner = runner or subprocess.run
    running = False
    last_error = None
    if exists:
        try:
            if name == "darwin":
                result = _run(runner, ["launchctl", "print", f"gui/{os.getuid()}/{LAUNCHD_LABEL}"])
            else:
                result = _run(runner, ["systemctl", "--user", "is-active", f"{SERVICE_NAME}.service"])
            running = getattr(result, "returncode", 0) == 0
            if not running:
                last_error = "service is not active"
        except ServiceManagerError as error:
            last_error = str(error)[:200]
    result = {
        "platform": name,
        "available": True,
        "installed": exists,
        "running": running,
        "service_name": SERVICE_NAME,
        "unit_path": str(unit_path),
        "version": app_version,
        "last_error": last_error,
    }
    if use_cache:
        _status_cache[cache_key] = (time.monotonic(), dict(result))
    return result
