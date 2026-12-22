"""Configuration and service commands for the OpenTalos desktop shell."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from apps.runtime_paths import is_frozen, resource_root, user_data_dir


class DesktopConfigError(RuntimeError):
    """Raised when the desktop app cannot construct a required local command."""


@dataclass(frozen=True)
class ServiceSpec:
    """One local service supervised by the desktop application."""

    name: str
    command: tuple[str, ...]
    cwd: Path
    environment: dict[str, str]
    health_url: str
    expect_json: bool
    startup_timeout: float
    # Optional endpoint that reports which build is actually serving the port,
    # so a leftover process from a previous install is not silently reused.
    identity_url: str | None = None


@dataclass(frozen=True)
class DesktopConfig:
    """Resolved paths, ports, and child-process commands for the desktop app."""

    root: Path
    resource_root: Path
    data_dir: Path
    frozen: bool
    api_port: int
    gateway_port: int
    agent_eval_port: int
    agentrl_port: int
    agentrl_capture_port: int
    agentrl_verl_worker_port: int
    agentrl_eval_worker_port: int
    web_port: int
    host: str
    web_mode: str
    startup_timeout: float
    web_startup_timeout: float
    # Version baked into the bundled runtime/version.json, used to verify that a
    # listening service belongs to this build.
    version: str | None = None

    @classmethod
    def from_env(
        cls,
        *,
        root: Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> DesktopConfig:
        source = dict(os.environ if env is None else env)
        repo_root = Path(root or Path(__file__).resolve().parents[2]).resolve()
        frozen = (
            source.get("OPENTALOS_FROZEN") == "1"
            if "OPENTALOS_FROZEN" in source
            else is_frozen()
        )
        resources = resource_root(
            frozen=frozen,
            source_root=repo_root,
            env=source,
        )
        data = user_data_dir(
            frozen=frozen,
            source_root=repo_root,
            env=source,
        )
        api_port = _read_int(source, "API_PORT", 8400)
        gateway_port = _read_int(source, "GATEWAY_PORT", 3421)
        agent_eval_port = _read_int(source, "AGENTEVAL_PORT", 8440)
        agentrl_port = _read_int(source, "AGENTRL_PORT", 8420)
        agentrl_capture_port = _read_int(
            source, "AGENTRL_CAPTURE_PROXY_PORT", 8423
        )
        agentrl_verl_worker_port = _read_int(
            source, "AGENTRL_VERL_WORKER_PORT", 8421
        )
        agentrl_eval_worker_port = _read_int(
            source, "AGENTRL_EVAL_WORKER_PORT", 8424
        )
        web_port = _read_int(source, "WEB_PORT", 3010)
        host = source.get("OPENTALOS_DESKTOP_HOST", "127.0.0.1")

        requested_mode = source.get("OPENTALOS_DESKTOP_WEB_MODE", "auto")
        if requested_mode not in {"auto", "dev", "start"}:
            raise DesktopConfigError(
                "OPENTALOS_DESKTOP_WEB_MODE must be auto, dev, or start"
            )
        has_build = (repo_root / "apps" / "web" / ".next" / "BUILD_ID").is_file()
        # NEXT_PUBLIC_* values are compiled into a production build. A non-default
        # API port therefore requires the dev server so the URL is not stale.
        web_mode = "start" if frozen else (
            "start"
            if (
                requested_mode == "auto"
                and has_build
                and api_port == 8400
                and agent_eval_port == 8440
                and agentrl_port == 8420
            )
            else "dev"
            if requested_mode == "auto"
            else requested_mode
        )

        return cls(
            root=repo_root,
            resource_root=resources,
            data_dir=data,
            frozen=frozen,
            api_port=api_port,
            gateway_port=gateway_port,
            agent_eval_port=agent_eval_port,
            agentrl_port=agentrl_port,
            agentrl_capture_port=agentrl_capture_port,
            agentrl_verl_worker_port=agentrl_verl_worker_port,
            agentrl_eval_worker_port=agentrl_eval_worker_port,
            web_port=web_port,
            host=host,
            web_mode=web_mode,
            startup_timeout=float(source.get("OPENTALOS_DESKTOP_STARTUP_TIMEOUT", "90")),
            web_startup_timeout=float(
                source.get("OPENTALOS_DESKTOP_WEB_STARTUP_TIMEOUT", "240")
            ),
            version=_bundled_version(resources),
        )

    @property
    def api_url(self) -> str:
        return f"http://{self.host}:{self.api_port}"

    @property
    def web_url(self) -> str:
        return f"http://{self.host}:{self.web_port}"

    @property
    def gateway_url(self) -> str:
        return f"http://{self.host}:{self.gateway_port}"

    @property
    def agent_eval_url(self) -> str:
        return f"http://{self.host}:{self.agent_eval_port}"

    @property
    def agentrl_url(self) -> str:
        return f"http://{self.host}:{self.agentrl_port}"

    @property
    def agentrl_capture_proxy_url(self) -> str:
        return f"http://{self.host}:{self.agentrl_capture_port}"

    @property
    def agentrl_verl_worker_url(self) -> str:
        return f"http://{self.host}:{self.agentrl_verl_worker_port}"

    @property
    def agentrl_eval_worker_url(self) -> str:
        return f"http://{self.host}:{self.agentrl_eval_worker_port}"

    @property
    def web_executable(self) -> Path:
        if self.frozen:
            suffix = ".exe" if os.name == "nt" else ""
            return self.resource_root / "runtime" / "node" / f"node{suffix}"
        return self.root / "apps" / "web" / "node_modules" / ".bin" / "next"

    @property
    def bundled_web_server(self) -> Path:
        return self.resource_root / "runtime" / "web" / "apps" / "web" / "server.js"

    def api_command(self) -> tuple[str, ...]:
        if self.frozen:
            return (
                sys.executable,
                "--internal-service",
                "api",
                "--host",
                self.host,
                "--port",
                str(self.api_port),
            )
        return (
            sys.executable,
            "-m",
            "uvicorn",
            "main:app",
            "--app-dir",
            str(self.root / "apps" / "api"),
            "--host",
            self.host,
            "--port",
            str(self.api_port),
        )

    def web_command(self) -> tuple[str, ...]:
        if self.frozen:
            if not self.web_executable.is_file():
                raise DesktopConfigError(
                    f"bundled Node runtime not found: {self.web_executable}"
                )
            if not self.bundled_web_server.is_file():
                raise DesktopConfigError(
                    f"bundled Next.js server not found: {self.bundled_web_server}"
                )
            return (str(self.web_executable), str(self.bundled_web_server))
        if not self.web_executable.is_file():
            raise DesktopConfigError(
                f"next executable not found: {self.web_executable}; run pnpm -C apps/web install"
            )
        if self.web_mode == "start" and not (
            self.root / "apps" / "web" / ".next" / "BUILD_ID"
        ).is_file():
            raise DesktopConfigError("Next.js production build is missing; run pnpm -C apps/web build")
        return (
            str(self.web_executable),
            self.web_mode,
            "-H",
            self.host,
            "-p",
            str(self.web_port),
        )

    def gateway_command(self) -> tuple[str, ...]:
        if self.frozen:
            return (
                sys.executable,
                "--internal-service",
                "gateway",
                "--host",
                self.host,
                "--port",
                str(self.gateway_port),
            )
        return (
            sys.executable,
            "-m",
            "uvicorn",
            "main:app",
            "--app-dir",
            str(self.root / "apps" / "gateway"),
            "--host",
            self.host,
            "--port",
            str(self.gateway_port),
        )

    def agent_eval_command(self) -> tuple[str, ...]:
        if self.frozen:
            return (
                sys.executable,
                "--internal-service",
                "agenteval",
                "--host",
                self.host,
                "--port",
                str(self.agent_eval_port),
            )
        return (
            sys.executable,
            "-m",
            "uvicorn",
            "agenteval.service:app",
            "--host",
            self.host,
            "--port",
            str(self.agent_eval_port),
        )

    def agentrl_command(self) -> tuple[str, ...]:
        if self.frozen:
            return (
                sys.executable,
                "--internal-service",
                "agentrl",
                "--host",
                self.host,
                "--port",
                str(self.agentrl_port),
            )
        return (
            sys.executable,
            "-m",
            "uvicorn",
            "main:app",
            "--app-dir",
            str(self.root / "agentrl"),
            "--host",
            self.host,
            "--port",
            str(self.agentrl_port),
        )

    def agentrl_capture_proxy_command(self) -> tuple[str, ...]:
        if self.frozen:
            return (
                sys.executable,
                "--internal-service",
                "agentrl-capture-proxy",
                "--host",
                self.host,
                "--port",
                str(self.agentrl_capture_port),
            )
        return (sys.executable, "-m", "capture_proxy")

    def agentrl_verl_worker_command(self) -> tuple[str, ...]:
        if self.frozen:
            return (
                sys.executable,
                "--internal-service",
                "agentrl-verl-worker",
                "--host",
                self.host,
                "--port",
                str(self.agentrl_verl_worker_port),
            )
        return (sys.executable, "-m", "workers.verl_worker")

    def agentrl_eval_worker_command(self) -> tuple[str, ...]:
        if self.frozen:
            return (
                sys.executable,
                "--internal-service",
                "agentrl-eval-worker",
                "--host",
                self.host,
                "--port",
                str(self.agentrl_eval_worker_port),
            )
        return (sys.executable, "-m", "workers.eval_worker")

    def _agentrl_python_environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        if not self.frozen:
            project_path = str(self.root / "agentrl")
            current = environment.get("PYTHONPATH")
            environment["PYTHONPATH"] = (
                f"{project_path}{os.pathsep}{current}"
                if current
                else project_path
            )
        environment["OPENTALOS_DATA_DIR"] = str(self.data_dir)
        environment["OPENTALOS_RESOURCE_ROOT"] = str(self.resource_root)
        return environment

    def _local_demo_script(self) -> Path:
        if self.frozen:
            return (
                self.resource_root
                / "runtime"
                / "agentrl"
                / "workers"
                / "local_demo.py"
            )
        return self.root / "agentrl" / "workers" / "local_demo.py"

    def _local_demo_command(self, mode: str) -> str:
        import shlex

        script = self._local_demo_script()
        if self.frozen:
            parts = [
                sys.executable,
                "--internal-python-script",
                str(script),
                mode,
            ]
        else:
            parts = [sys.executable, str(script), mode]
        return shlex.join(parts)

    def api_environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        pythonpath = str(self.root / "packages")
        current = environment.get("PYTHONPATH")
        environment["PYTHONPATH"] = (
            f"{pythonpath}{os.pathsep}{current}" if current else pythonpath
        )
        environment["CORS_ORIGINS"] = ",".join(
            (
                self.web_url,
                f"http://localhost:{self.web_port}",
            )
        )
        environment["OPENTALOS_GATEWAY_URL"] = f"{self.gateway_url}/v1"
        environment["OPENTALOS_DATA_DIR"] = str(self.data_dir)
        environment["OPENTALOS_RESOURCE_ROOT"] = str(self.resource_root)
        return environment

    def web_environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        environment["NEXT_PUBLIC_API_URL"] = self.api_url
        environment["NEXT_PUBLIC_GATEWAY_URL"] = self.gateway_url
        environment["PORT"] = str(self.web_port)
        environment["HOSTNAME"] = self.host
        environment["OPENTALOS_DATA_DIR"] = str(self.data_dir)
        environment["OPENTALOS_RESOURCE_ROOT"] = str(self.resource_root)
        environment["NEXT_PUBLIC_AGENTRL_URL"] = self.agentrl_url
        environment["NEXT_PUBLIC_AGENTEVAL_URL"] = self.agent_eval_url
        environment.setdefault("NEXT_PUBLIC_DEEPRESEARCH_URL", "http://localhost:8441")
        return environment

    def gateway_environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        pythonpath = str(self.root / "packages")
        current = environment.get("PYTHONPATH")
        environment["PYTHONPATH"] = (
            f"{pythonpath}{os.pathsep}{current}" if current else pythonpath
        )
        environment["GATEWAY_CORS_ORIGINS"] = ",".join(
            (self.web_url, f"http://localhost:{self.web_port}")
        )
        environment["OPENTALOS_GATEWAY_LOCAL_TOKEN"] = os.environ.get(
            "OPENTALOS_GATEWAY_LOCAL_TOKEN", "opentalos-local"
        )
        environment["OPENTALOS_DATA_DIR"] = str(self.data_dir)
        environment["OPENTALOS_RESOURCE_ROOT"] = str(self.resource_root)
        environment["OPENTALOS_BILLING_ENABLED"] = os.environ.get(
            "OPENTALOS_BILLING_ENABLED", "1"
        )
        return environment

    def agent_eval_environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        if not self.frozen:
            project_path = str(self.root / "agenteval")
            current = environment.get("PYTHONPATH")
            environment["PYTHONPATH"] = (
                f"{project_path}{os.pathsep}{current}" if current else project_path
            )
        environment["OPENTALOS_BASE_URL"] = self.api_url
        # Let agenteval offer the app's configured models as pure-LLM targets:
        # it lists the local gateway's models and calls them with the local token.
        environment["OPENTALOS_GATEWAY_URL"] = f"{self.gateway_url}/v1"
        environment["OPENTALOS_GATEWAY_LOCAL_TOKEN"] = os.environ.get(
            "OPENTALOS_GATEWAY_LOCAL_TOKEN", "opentalos-local"
        )
        environment["OPENTALOS_EVAL_DATA_DIR"] = str(self.data_dir / "agent-eval")
        environment["OPENTALOS_EVAL_HOST"] = self.host
        environment["OPENTALOS_EVAL_PORT"] = str(self.agent_eval_port)
        environment["CORS_ORIGINS"] = ",".join(
            (self.web_url, f"http://localhost:{self.web_port}")
        )
        return environment

    def agentrl_environment(self) -> dict[str, str]:
        environment = self._agentrl_python_environment()
        environment["AGENTRL_DATA_DIR"] = str(self.data_dir / "agentrl")
        environment["OPENTALOS_BASE_URL"] = self.api_url
        environment["AGENTRL_PUBLIC_URL"] = self.agentrl_url
        environment["CORS_ORIGINS"] = ",".join(
            (self.web_url, f"http://localhost:{self.web_port}")
        )
        environment.setdefault(
            "AGENTRL_CAPTURE_PROXY_URL", self.agentrl_capture_proxy_url
        )
        environment.setdefault(
            "AGENTRL_VERL_WORKER_URL", self.agentrl_verl_worker_url
        )
        environment.setdefault(
            "AGENTRL_EVAL_WORKER_URL", self.agentrl_eval_worker_url
        )
        environment.setdefault("AGENTRL_DYNAMIC_CAPTURE_PROXY", "1")
        return environment

    def agentrl_capture_proxy_environment(self) -> dict[str, str]:
        environment = self._agentrl_python_environment()
        environment["AGENTRL_DYNAMIC_CAPTURE"] = "1"
        environment["AGENTRL_CONTROL_PLANE_URL"] = self.agentrl_url
        environment.setdefault(
            "AGENTRL_UPSTREAM_BASE_URL", f"{self.gateway_url}/v1"
        )
        environment.setdefault("AGENTRL_TOKENIZER_URL", "local")
        environment["AGENTRL_TOKENIZER_FALLBACK_LOCAL"] = "1"
        environment.setdefault(
            "AGENTRL_UPSTREAM_API_KEY",
            os.environ.get("OPENTALOS_GATEWAY_LOCAL_TOKEN", "opentalos-local"),
        )
        environment["AGENTRL_CAPTURE_PROXY_HOST"] = self.host
        environment["AGENTRL_CAPTURE_PROXY_PORT"] = str(self.agentrl_capture_port)
        return environment

    def agentrl_verl_worker_environment(self) -> dict[str, str]:
        environment = self._agentrl_python_environment()
        environment["AGENTRL_VERL_WORKER_DATA_DIR"] = str(
            self.data_dir / "agentrl" / "workers" / "verl"
        )
        environment["AGENTRL_VERL_ALLOW_SIMULATION"] = "1"
        environment.setdefault(
            "AGENTRL_VERL_COMMAND", self._local_demo_command("train")
        )
        environment["AGENTRL_VERL_WORKER_HOST"] = self.host
        environment["AGENTRL_VERL_WORKER_PORT"] = str(
            self.agentrl_verl_worker_port
        )
        return environment

    def agentrl_eval_worker_environment(self) -> dict[str, str]:
        environment = self._agentrl_python_environment()
        environment["AGENTRL_EVAL_WORKER_DATA_DIR"] = str(
            self.data_dir / "agentrl" / "workers" / "eval"
        )
        environment["AGENTRL_EVAL_ALLOW_SIMULATION"] = "1"
        environment.setdefault(
            "AGENTRL_EVAL_COMMAND", self._local_demo_command("eval")
        )
        environment["AGENTRL_EVAL_WORKER_HOST"] = self.host
        environment["AGENTRL_EVAL_WORKER_PORT"] = str(
            self.agentrl_eval_worker_port
        )
        return environment

    def services(self) -> tuple[ServiceSpec, ...]:
        return (
            ServiceSpec(
                name="api",
                command=self.api_command(),
                cwd=self.root,
                environment=self.api_environment(),
                health_url=f"{self.api_url}/health",
                expect_json=True,
                startup_timeout=self.startup_timeout,
            ),
            ServiceSpec(
                name="gateway",
                command=self.gateway_command(),
                cwd=self.root,
                environment=self.gateway_environment(),
                health_url=f"{self.gateway_url}/health",
                expect_json=True,
                startup_timeout=self.startup_timeout,
            ),
            ServiceSpec(
                name="agentrl",
                command=self.agentrl_command(),
                cwd=(
                    self.resource_root / "runtime" / "agentrl"
                    if self.frozen
                    else self.root / "agentrl"
                ),
                environment=self.agentrl_environment(),
                health_url=f"{self.agentrl_url}/health",
                expect_json=True,
                startup_timeout=self.startup_timeout,
            ),
            ServiceSpec(
                name="agentrl-capture-proxy",
                command=self.agentrl_capture_proxy_command(),
                cwd=(
                    self.resource_root / "runtime" / "agentrl"
                    if self.frozen
                    else self.root / "agentrl"
                ),
                environment=self.agentrl_capture_proxy_environment(),
                health_url=f"{self.agentrl_capture_proxy_url}/health",
                expect_json=True,
                startup_timeout=self.startup_timeout,
            ),
            ServiceSpec(
                name="agentrl-verl-worker",
                command=self.agentrl_verl_worker_command(),
                cwd=(
                    self.resource_root / "runtime" / "agentrl"
                    if self.frozen
                    else self.root / "agentrl"
                ),
                environment=self.agentrl_verl_worker_environment(),
                health_url=f"{self.agentrl_verl_worker_url}/health",
                expect_json=True,
                startup_timeout=self.startup_timeout,
            ),
            ServiceSpec(
                name="agentrl-eval-worker",
                command=self.agentrl_eval_worker_command(),
                cwd=(
                    self.resource_root / "runtime" / "agentrl"
                    if self.frozen
                    else self.root / "agentrl"
                ),
                environment=self.agentrl_eval_worker_environment(),
                health_url=f"{self.agentrl_eval_worker_url}/health",
                expect_json=True,
                startup_timeout=self.startup_timeout,
            ),
            ServiceSpec(
                name="agenteval",
                command=self.agent_eval_command(),
                cwd=self.root,
                environment=self.agent_eval_environment(),
                health_url=f"{self.agent_eval_url}/health",
                expect_json=True,
                startup_timeout=self.startup_timeout,
            ),
            ServiceSpec(
                name="web",
                command=self.web_command(),
                cwd=(
                    self.resource_root / "runtime" / "web"
                    if self.frozen
                    else self.root / "apps" / "web"
                ),
                environment=self.web_environment(),
                health_url=self.web_url,
                expect_json=False,
                startup_timeout=self.web_startup_timeout,
                identity_url=f"{self.web_url}/api/version",
            ),
        )


def _bundled_version(resources: Path) -> str | None:
    """Version of the packaged runtime, or None for a source checkout."""
    try:
        payload = json.loads(
            (resources / "runtime" / "version.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return None
    version = payload.get("version")
    return str(version) if version else None


def _read_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise DesktopConfigError(f"{name} must be an integer") from error
    if not 1 <= value <= 65535:
        raise DesktopConfigError(f"{name} must be between 1 and 65535")
    return value
