"""External agent version probes and transactional config writes."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

ADAPTERS: tuple[dict[str, Any], ...] = (
    {"id": "codex", "label": "Codex", "config_format": "toml", "min_version": "0.1.0"},
    {"id": "claude", "label": "Claude Code", "config_format": "json", "min_version": "1.0.0"},
    {"id": "pi", "label": "Pi", "config_format": "json", "min_version": "0.1.0"},
    {"id": "dsh", "label": "dsh", "config_format": "text", "min_version": "0.0.1"},
)


class ExternalAgentError(ValueError):
    """Raised for unsupported adapters, bad versions, or config failures."""


def adapter(agent_id: str) -> dict[str, Any]:
    for item in ADAPTERS:
        if item["id"] == agent_id:
            return dict(item)
    raise ExternalAgentError(f"unknown external agent: {agent_id}")


def probe_version(command: list[str], *, timeout: float = 5) -> str:
    if not command:
        raise ExternalAgentError("command is required")
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ExternalAgentError(str(error)) from error
    text = (result.stdout or result.stderr or "").strip()
    match = re.search(r"\d+\.\d+(?:\.\d+)?", text)
    if match is None:
        raise ExternalAgentError("version not found in command output")
    return match.group(0)


def version_at_least(version: str, minimum: str) -> bool:
    def parts(value: str) -> tuple[int, ...]:
        return tuple(int(part) for part in re.findall(r"\d+", value)[:3])

    left, right = parts(version), parts(minimum)
    length = max(len(left), len(right))
    return left + (0,) * (length - len(left)) >= right + (0,) * (length - len(right))


class ConfigTransaction:
    """Atomic file write with an on-disk backup and explicit rollback."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path).expanduser().resolve()
        self.backup_path: Path | None = None
        self._before: bytes | None = None

    def apply(self, content: str) -> dict[str, Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._before = self.path.read_bytes() if self.path.exists() else None
        suffix = f".opentalos-backup-{int(time.time() * 1000)}"
        if self._before is not None:
            self.backup_path = self.path.with_name(self.path.name + suffix)
            self.backup_path.write_bytes(self._before)
        fd, temp_name = tempfile.mkstemp(
            dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp"
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, self.path)
            if self.path.read_text(encoding="utf-8") != content:
                raise ExternalAgentError("config verification failed")
        except Exception:
            temp_path.unlink(missing_ok=True)
            self.rollback()
            raise
        return {
            "path": str(self.path),
            "backup_path": str(self.backup_path) if self.backup_path else None,
            "existed": self._before is not None,
        }

    @staticmethod
    def restore(path: Path | str, backup_path: Path | str) -> None:
        target = Path(path).expanduser().resolve()
        backup = Path(backup_path).expanduser().resolve()
        if not backup.is_file():
            raise ExternalAgentError("backup file not found")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(backup, target)

    def rollback(self) -> None:
        if self._before is None:
            self.path.unlink(missing_ok=True)
        else:
            self.path.write_bytes(self._before)
        if self.backup_path is not None and self.backup_path.exists():
            self.backup_path.unlink(missing_ok=True)
