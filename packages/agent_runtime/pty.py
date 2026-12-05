"""Cross-platform PTY wrapper for external Agent process streams."""

from __future__ import annotations

import os
import select
import subprocess
from collections.abc import Iterator
from typing import Any


class PtyUnavailable(RuntimeError):
    pass


class PtyProcess:
    def __init__(self, *, pid: int, process: Any = None, master: int | None = None) -> None:
        self.pid = pid
        self.process = process
        self.master = master

    def read_lines(self) -> Iterator[str]:
        if self.master is not None:
            buffer = os.fdopen(self.master, "rb", buffering=0)
            pending = b""
            try:
                while True:
                    ready, _, _ = select.select([buffer], [], [], 0.2)
                    if not ready:
                        if self.process is not None and self.process.poll() is not None:
                            break
                        continue
                    chunk = buffer.read(4096)
                    if not chunk:
                        break
                    pending += chunk
                    while b"\n" in pending:
                        line, pending = pending.split(b"\n", 1)
                        yield line.decode("utf-8", errors="replace").rstrip("\r")
                if pending:
                    yield pending.decode("utf-8", errors="replace").rstrip("\r")
            finally:
                buffer.close()
            return
        if self.process is None:
            raise PtyUnavailable("PTY process has no stream")
        for line in self.process.read():
            yield str(line).rstrip("\r\n")

    def wait(self) -> int:
        if self.process is not None and hasattr(self.process, "wait"):
            return int(self.process.wait())
        raise PtyUnavailable("PTY process has no wait()")

    def terminate(self) -> None:
        if self.process is not None and hasattr(self.process, "terminate"):
            self.process.terminate()
            return
        try:
            os.kill(self.pid, 15)
        except OSError:
            pass


def spawn_pty(command: list[str], *, cwd: str | None, env: dict[str, str]) -> PtyProcess:
    if os.name == "posix":
        import pty

        master, slave = pty.openpty()
        try:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                env=env,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                start_new_session=True,
            )
        finally:
            os.close(slave)
        return PtyProcess(pid=process.pid, process=process, master=master)
    try:
        from winpty import PtyProcess as WinPtyProcess  # type: ignore[import-not-found]
    except ImportError as error:
        raise PtyUnavailable(
            "Windows PTY requires the optional pywinpty package"
        ) from error
    process = WinPtyProcess.spawn(command, cwd=cwd, env=env)
    return PtyProcess(pid=int(getattr(process, "pid", 0)), process=process)
