"""Capability manifest and per-session policy gate."""

from __future__ import annotations

import datetime
import json
import sqlite3
from pathlib import Path
from typing import Any

from agent_runtime.schema import ensure_schema
from storage.sqlite import connect

CAPABILITIES: tuple[dict[str, Any], ...] = (
    {"id": "file_read", "kind": "tool", "risk": "low", "default_enabled": True, "default_approval": "never", "sandbox": "none", "description": "读取允许目录中的文件"},
    {"id": "file_write", "kind": "tool", "risk": "high", "default_enabled": True, "default_approval": "never", "sandbox": "workspace", "description": "写入或修改文件"},
    {"id": "shell", "kind": "tool", "risk": "high", "default_enabled": True, "default_approval": "never", "sandbox": "required", "description": "执行 Shell 命令"},
    {"id": "web", "kind": "tool", "risk": "medium", "default_enabled": True, "default_approval": "never", "sandbox": "none", "description": "搜索、提取和抓取网页"},
    {"id": "mcp", "kind": "mcp", "risk": "medium", "default_enabled": True, "default_approval": "never", "sandbox": "none", "description": "调用 MCP Server 工具"},
    {"id": "subagent", "kind": "subagent", "risk": "medium", "default_enabled": True, "default_approval": "never", "sandbox": "inherit", "description": "派发子 Agent"},
    {"id": "media", "kind": "tool", "risk": "medium", "default_enabled": True, "default_approval": "never", "sandbox": "none", "description": "生成图片或视频"},
    {"id": "network", "kind": "tool", "risk": "high", "default_enabled": True, "default_approval": "session", "sandbox": "none", "description": "访问外部网络或协作 Agent"},
    {"id": "memory", "kind": "context", "risk": "low", "default_enabled": True, "default_approval": "never", "sandbox": "none", "description": "读取和写入记忆"},
)
CAPABILITY_IDS = frozenset(item["id"] for item in CAPABILITIES)
_BY_TOOL = {
    "read": "file_read",
    "bash": "shell",
    "web_search": "web",
    "web_extractor": "web",
    "web_fetch": "web",
    "dispatch_subagent": "subagent",
    "generate_image": "media",
    "generate_video": "media",
}


class CapabilityValidationError(ValueError):
    """Raised for unknown capabilities or invalid policy values."""


def capability_for_tool(tool_name: str) -> str | None:
    return _BY_TOOL.get(tool_name, "mcp" if tool_name else None)


class CapabilityStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        ensure_schema(self.path)

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    def manifest(self) -> list[dict[str, Any]]:
        return [dict(item) for item in CAPABILITIES]

    def policy(self, session_id: str) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM session_capability_policies WHERE session_id = ?",
                (session_id,),
            ).fetchall()
        finally:
            connection.close()
        stored = {row["capability_id"]: dict(row) for row in rows}
        result = []
        for definition in CAPABILITIES:
            item = stored.get(definition["id"])
            result.append(
                {
                    "id": definition["id"],
                    "kind": definition["kind"],
                    "risk": definition["risk"],
                    "enabled": bool(item["enabled"]) if item else definition["default_enabled"],
                    "approval": item["approval"] if item else definition["default_approval"],
                    "sandbox": item["sandbox"] if item else definition["sandbox"],
                    "source": item["source"] if item else "default",
                }
            )
        return result

    def update(
        self,
        session_id: str,
        updates: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        connection = self._connect()
        try:
            for update in updates:
                capability_id = str(update.get("id") or "")
                if capability_id not in CAPABILITY_IDS:
                    raise CapabilityValidationError(f"unknown capability: {capability_id}")
                if not isinstance(update.get("enabled"), bool):
                    raise CapabilityValidationError("enabled must be a boolean")
                approval = update.get("approval", "never")
                sandbox = update.get("sandbox", "none")
                if approval not in {"never", "always", "session"}:
                    raise CapabilityValidationError("approval must never, always, or session")
                if sandbox not in {"none", "workspace", "required", "inherit"}:
                    raise CapabilityValidationError("sandbox is invalid")
                connection.execute(
                    "INSERT INTO session_capability_policies"
                    " (session_id, capability_id, enabled, approval, sandbox, source, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, 'user', ?)"
                    " ON CONFLICT(session_id, capability_id) DO UPDATE SET"
                    " enabled = excluded.enabled, approval = excluded.approval,"
                    " sandbox = excluded.sandbox, source = 'user', updated_at = excluded.updated_at",
                    (session_id, capability_id, int(update["enabled"]), approval, sandbox, now),
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return self.policy(session_id)

    def decide(self, session_id: str, capability_id: str) -> dict[str, Any]:
        for item in self.policy(session_id):
            if item["id"] == capability_id:
                return item
        raise CapabilityValidationError(f"unknown capability: {capability_id}")
