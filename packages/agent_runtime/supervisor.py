"""Minimal external-agent process supervisor.

This is intentionally a small building block: spawn a local command, stream
stdout/stderr into Session events, and converge the AgentRun on exit.  PTY
allocation and Windows ConPTY can be added behind the same interface later.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
from pathlib import Path
from typing import Any

from agent_runtime.pty import PtyUnavailable, spawn_pty
from agent_runtime.sessions import SessionStore


class SupervisorError(ValueError):
    """Raised when an external Agent process cannot be started or found."""


class ExternalAgentSupervisor:
    def __init__(self, sessions: SessionStore) -> None:
        self.sessions = sessions
        self._processes: dict[str, subprocess.Popen[str]] = {}
        self._lock = threading.Lock()

    def start(
        self,
        session_id: str,
        run_id: str,
        *,
        command: list[str],
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        use_pty: bool = True,
    ) -> dict[str, Any]:
        if not command or not all(isinstance(part, str) and part for part in command):
            raise SupervisorError("command must be a non-empty string list")
        run = self.sessions.get_agent_run(run_id)
        if run is None or run["session_id"] != session_id:
            raise SupervisorError("agent run not found")
        workdir = Path(cwd).expanduser() if cwd else None
        if workdir is not None and not workdir.is_dir():
            raise SupervisorError("cwd does not exist")
        process_env = dict(os.environ)
        for key, value in (env or {}).items():
            if key and isinstance(value, str):
                process_env[key] = value
        process: Any = None
        pty_process = None
        if use_pty:
            try:
                pty_process = spawn_pty(
                    command,
                    cwd=str(workdir) if workdir else None,
                    env=process_env,
                )
                process = pty_process
            except PtyUnavailable:
                pty_process = None
        if process is None:
            try:
                process = subprocess.Popen(
                    command,
                    cwd=str(workdir) if workdir else None,
                    env=process_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                    start_new_session=os.name == "posix",
                )
            except OSError as error:
                raise SupervisorError(str(error)) from error
        with self._lock:
            self._processes[run_id] = process
        self.sessions.events.append(
            session_id,
            "external.stdout",
            {"line": f"started pid {process.pid}", "pid": process.pid},
            turn_id=run.get("turn_id"),
            agent_run_id=run_id,
        )
        if pty_process is not None:
            threading.Thread(
                target=self._stream_pty,
                args=(session_id, run_id, pty_process),
                daemon=True,
            ).start()
        else:
            threading.Thread(
                target=self._stream,
                args=(session_id, run_id, process, process.stdout, "external.stdout"),
                daemon=True,
            ).start()
            threading.Thread(
                target=self._stream,
                args=(session_id, run_id, process, process.stderr, "external.stderr"),
                daemon=True,
            ).start()
        threading.Thread(
            target=self._wait,
            args=(session_id, run_id, process),
            daemon=True,
        ).start()
        return {"run_id": run_id, "pid": process.pid}

    def stop(self, run_id: str) -> bool:
        with self._lock:
            process = self._processes.get(run_id)
        if process is None or process.poll() is not None:
            return False
        try:
            if os.name == "posix" and hasattr(process, "master"):
                os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            elif hasattr(process, "terminate") and not hasattr(process, "stdout"):
                process.terminate()
            elif os.name == "posix":
                os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            else:
                process.terminate()
        except OSError:
            process.terminate()
        return True

    def _stream_pty(self, session_id: str, run_id: str, process: Any) -> None:
        try:
            for line in process.read_lines():
                self.sessions.events.append(
                    session_id, "external.stdout", {"line": line}, agent_run_id=run_id
                )
        except Exception:  # noqa: BLE001 - process exit closes the PTY
            pass

    def _stream(
        self,
        session_id: str,
        run_id: str,
        process: subprocess.Popen[str],
        stream: Any,
        event_type: str,
    ) -> None:
        if stream is None:
            return
        try:
            for line in stream:
                self.sessions.events.append(
                    session_id,
                    event_type,
                    {"line": line.rstrip("\n")},
                    agent_run_id=run_id,
                )
        finally:
            stream.close()

    def _wait(
        self,
        session_id: str,
        run_id: str,
        process: subprocess.Popen[str],
    ) -> None:
        code = process.wait()
        with self._lock:
            self._processes.pop(run_id, None)
        self.sessions.events.append(
            session_id,
            "external.exited",
            {"exit_code": code},
            agent_run_id=run_id,
        )
        try:
            self.sessions.finish_agent_run(
                run_id,
                status="completed" if code == 0 else "failed",
                exit_code=code,
                error=None if code == 0 else f"process exited with {code}",
            )
        except Exception:  # noqa: BLE001 - run may already be terminal
            pass
