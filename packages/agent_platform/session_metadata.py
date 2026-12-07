"""Session metadata and tool/skill counts from local Agent logs."""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from agent_platform.sessions import _clean_prompt

_SESSION_UUID = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
    re.IGNORECASE,
)
_SOURCE_LABELS = {
    "codex": "Codex",
    "claude": "Claude Code",
    "pi": "Pi",
    "dsh": "DeepSeek Harness",
    "workbuddy": "WorkBuddy",
}
_CORE_TOOLS = {
    "bash", "read", "write", "edit", "apply_patch", "exec_command",
    "write_stdin", "update_plan", "js", "glob", "grep", "webfetch",
    "websearch", "todowrite", "notebookedit", "task", "view_image",
    "python", "search", "list", "ls", "cat", "sed", "find",
}


def _json_lines(path: Path) -> Iterator[dict[str, Any]]:
    try:
        opener = path.open("rb")
        if path.suffix == ".zstd":
            import zstandard

            payload = zstandard.ZstdDecompressor().stream_reader(opener).read()
            lines = payload.decode("utf-8", errors="replace").splitlines()
        else:
            lines = opener.read().decode("utf-8", errors="replace").splitlines()
        for raw_line in lines:
            text = raw_line.strip()
            if not text:
                continue
            try:
                row = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                yield row
    except (OSError, ImportError):
        return


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _session_id(path: Path) -> str:
    match = _SESSION_UUID.search(str(path))
    return match.group(1).lower() if match else path.stem


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = []
    for item in content:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict):
            if item.get("type") in {"toolCall", "tool_use", "toolResult", "tool_result"}:
                continue
            text = _text(item.get("text")) or _text(item.get("content"))
            if text:
                parts.append(text)
    return "\n".join(parts).strip()


def _title(text: str, fallback: str) -> str:
    value = " ".join(_clean_prompt(text).split())
    if not value:
        return fallback
    return value[:120] + ("…" if len(value) > 120 else "")


def _time(value: Any, path: Path, fallback: float) -> str:
    text = _text(value)
    if text:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone().strftime("%Y-%m-%dT%H:%M:%S.%f")
        except ValueError:
            pass
    return datetime.fromtimestamp(fallback).strftime("%Y-%m-%dT%H:%M:%S.%f")


def _day(value: Any) -> str:
    text = _text(value)
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _skill(name: str, arguments: Any) -> str | None:
    lower = name.lower()
    if lower in {"skill", "skills", "use_skill", "invoke_skill"}:
        if isinstance(arguments, dict):
            value = _text(arguments.get("name") or arguments.get("skill"))
            if value:
                return value
        return None
    if lower.startswith("mcp__"):
        return name.split("__")[-1]
    if lower not in _CORE_TOOLS:
        return name
    return None


class SessionMetadataScanner:
    def __init__(self, home: Path | None = None) -> None:
        self.home = Path(home or Path.home()).expanduser()
        self._cache: dict[str, tuple[int, int, float, dict[str, Any]]] = {}
        self._codex_titles: dict[str, str] | None = None

    def scan(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for source, paths, parser in (
            ("codex", self._paths(".codex/sessions", ".codex/archived_sessions"), self._codex),
            ("claude", self._paths(".claude/projects"), self._claude),
            ("pi", self._paths(".pi/agent/sessions"), self._pi),
            ("dsh", self._paths(".dsh/sessions"), self._dsh),
            ("workbuddy", self._paths(".workbuddy/projects"), self._workbuddy),
        ):
            for path in paths:
                try:
                    stat = path.stat()
                except OSError:
                    continue
                cached = self._cache.get(str(path))
                if cached and (
                    (cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size)
                    or time.monotonic() - cached[2] < 60
                ):
                    result.append(dict(cached[3]))
                    continue
                try:
                    item = parser(path)
                except OSError:
                    continue
                except Exception:  # noqa: BLE001 - a broken log must not kill the scan
                    continue
                self._cache[str(path)] = (
                    stat.st_mtime_ns,
                    stat.st_size,
                    time.monotonic(),
                    item,
                )
                result.append(dict(item))
        return result

    def _paths(self, *roots: str) -> list[Path]:
        paths: list[Path] = []
        for root in roots:
            base = self.home / root
            if base.is_dir():
                paths.extend(path for path in base.rglob("*") if path.is_file() and path.suffix in {".jsonl", ".zstd"})
        return sorted(paths, key=lambda path: path.stat().st_mtime, reverse=True)

    def _base(self, source: str, path: Path) -> dict[str, Any]:
        stat = path.stat()
        return {
            "id": f"{source}:{_session_id(path)}",
            "source": source,
            "agent": _SOURCE_LABELS[source],
            "session_id": _session_id(path),
            "title": "",
            "project": "",
            "cwd": "",
            "file": str(path),
            "size_bytes": stat.st_size,
            "started_at": _time(None, path, stat.st_mtime),
            "updated_at": _time(None, path, stat.st_mtime),
            "user_messages": 0,
            "assistant_messages": 0,
            "tool_calls": 0,
            "messages": 0,
            "models": [],
            "tools": Counter(),
            "skills": Counter(),
            "tool_days": Counter(),
            "compactions": 0,
            "compaction_tokens": [],
        }

    def _dsh(self, path: Path) -> dict[str, Any]:
        item = self._base("dsh", path)
        first_user = ""
        model = ""
        for row in _json_lines(path):
            kind = row.get("type")
            data = row.get("data")
            if kind == "session" and isinstance(data, dict):
                item["cwd"] = _text(data.get("cwd")) or item["cwd"]
                continue
            if kind == "request/header" and isinstance(data, dict):
                header = data.get("header")
                if isinstance(header, dict):
                    config = header.get("config")
                    if isinstance(config, dict):
                        model = _text(config.get("model")) or model
                continue
            if kind == "user/message" and isinstance(data, dict):
                text = _text(data.get("text")) or _content_text(data.get("content"))
                if text:
                    item["user_messages"] += 1
                    item["messages"] += 1
                    first_user = first_user or text
                continue
            if kind != "assistant/message" or not isinstance(data, dict):
                continue
            item["assistant_messages"] += 1
            item["messages"] += 1
            message = data.get("message")
            if not isinstance(message, dict):
                continue
            source = message.get("source")
            if isinstance(source, dict):
                model = _text(source.get("model")) or model
            content = message.get("content")
            if not isinstance(content, list):
                continue
            for part in content:
                if not isinstance(part, dict) or part.get("type") != "tool-call":
                    continue
                name = _text(part.get("name"))
                if not name:
                    continue
                item["tools"][name] += 1
                item["tool_calls"] += 1
                try:
                    day = datetime.fromtimestamp(float(row.get("time")) / 1000).strftime("%Y-%m-%d")
                except (TypeError, ValueError):
                    day = ""
                if day:
                    item["tool_days"][f"{name}|{day}"] += 1
        item["title"] = _title(first_user, f"DSH 会话 {item['session_id'][:8]}")
        item["project"] = Path(item["cwd"]).name if item["cwd"] else "未分组"
        item["models"] = [model] if model else []
        return item

    def _workbuddy(self, path: Path) -> dict[str, Any]:
        item = self._base("workbuddy", path)
        first_user = ""
        model = ""
        for row in _json_lines(path):
            kind = row.get("type")
            if kind == "ai-title":
                item["title"] = _text(row.get("aiTitle")) or item["title"]
                item["cwd"] = _text(row.get("cwd")) or item["cwd"]
                continue
            if kind == "file-history-snapshot":
                item["cwd"] = _text(row.get("cwd")) or item["cwd"]
                continue
            if kind != "message":
                continue
            role = row.get("role")
            content = row.get("content")
            provider = row.get("providerData")
            if isinstance(provider, dict):
                model = _text(provider.get("model")) or model
            if role == "user":
                text = _content_text(content)
                if text:
                    item["user_messages"] += 1
                    item["messages"] += 1
                    first_user = first_user or text
            elif role == "assistant":
                item["assistant_messages"] += 1
                item["messages"] += 1
                if isinstance(content, list):
                    for part in content:
                        if isinstance(part, dict) and part.get("type") in {"tool-call", "tool_use"}:
                            name = _text(part.get("name"))
                            if name:
                                item["tools"][name] += 1
                                item["tool_calls"] += 1
        item["title"] = item["title"] or _title(first_user, f"WorkBuddy 会话 {item['session_id'][:8]}")
        item["project"] = Path(item["cwd"]).name if item["cwd"] else "未分组"
        item["models"] = [model] if model else []
        return item

    def _codex_index(self) -> dict[str, str]:
        if self._codex_titles is None:
            titles: dict[str, str] = {}
            index = self.home / ".codex" / "session_index.jsonl"
            for row in _json_lines(index):
                session_id = _text(row.get("id"))
                title = _text(row.get("thread_name"))
                if session_id and title:
                    titles[session_id] = title
            self._codex_titles = titles
        return self._codex_titles

    def _codex(self, path: Path) -> dict[str, Any]:
        item = self._base("codex", path)
        model = ""
        first_user = ""
        for row in _json_lines(path):
            kind = row.get("type")
            payload = row.get("payload")
            if not isinstance(payload, dict):
                continue
            if kind == "session_meta":
                item["cwd"] = _text(payload.get("cwd")) or item["cwd"]
            elif kind == "turn_context":
                model = _text(payload.get("model")) or model
            elif kind == "compacted":
                item["compactions"] += 1
                tokens = int(payload.get("tokens_before") or payload.get("tokensBefore") or 0)
                if tokens:
                    item["compaction_tokens"].append(tokens)
            elif kind == "response_item":
                ptype = payload.get("type")
                if ptype == "message":
                    role = payload.get("role")
                    text = _content_text(payload.get("content"))
                    if role == "user" and text:
                        item["user_messages"] += 1
                        item["messages"] += 1
                        first_user = first_user or text
                    elif role == "assistant":
                        item["assistant_messages"] += 1
                        item["messages"] += 1
                elif ptype in {"function_call", "custom_tool_call"}:
                    name = _text(payload.get("name"))
                    if name:
                        item["tools"][name] += 1
                        item["tool_calls"] += 1
                        day = _day(row.get("timestamp"))
                        if day:
                            item["tool_days"][f"{name}|{day}"] += 1
                        skill = _skill(name, payload.get("arguments"))
                        if skill:
                            item["skills"][skill] += 1
        indexed_title = self._codex_index().get(item["session_id"], "")
        item["title"] = indexed_title or _title(first_user, f"Codex 会话 {item['session_id'][:8]}")
        item["project"] = Path(item["cwd"]).name if item["cwd"] else "未分组"
        item["models"] = [model] if model else []
        return item

    def _claude(self, path: Path) -> dict[str, Any]:
        item = self._base("claude", path)
        model = ""
        first_user = ""
        for row in _json_lines(path):
            kind = row.get("type")
            message = row.get("message")
            if not isinstance(message, dict):
                if kind == "user":
                    item["cwd"] = _text(row.get("cwd")) or item["cwd"]
                continue
            role = message.get("role")
            if kind == "user":
                text = _content_text(message.get("content"))
                if text:
                    item["user_messages"] += 1
                    item["messages"] += 1
                    first_user = first_user or text
                item["cwd"] = _text(row.get("cwd")) or item["cwd"]
            elif kind == "assistant":
                item["assistant_messages"] += 1
                item["messages"] += 1
                model = _text(message.get("model")) or model
                content = message.get("content")
                if isinstance(content, list):
                    for part in content:
                        if not isinstance(part, dict) or part.get("type") != "tool_use":
                            continue
                        name = _text(part.get("name"))
                        if not name:
                            continue
                        item["tools"][name] += 1
                        item["tool_calls"] += 1
                        day = _day(row.get("timestamp"))
                        if day:
                            item["tool_days"][f"{name}|{day}"] += 1
                        skill = _skill(name, part.get("input"))
                        if skill:
                            item["skills"][skill] += 1
        item["title"] = _title(first_user, f"Claude 会话 {item['session_id'][:8]}")
        item["project"] = Path(item["cwd"]).name if item["cwd"] else "未分组"
        item["models"] = [model] if model else []
        return item

    def _pi(self, path: Path) -> dict[str, Any]:
        item = self._base("pi", path)
        model = ""
        first_user = ""
        for row in _json_lines(path):
            kind = row.get("type")
            if kind == "session":
                item["cwd"] = _text(row.get("cwd")) or item["cwd"]
                continue
            if kind == "compaction":
                item["compactions"] += 1
                tokens = int(row.get("tokensBefore") or 0)
                if tokens:
                    item["compaction_tokens"].append(tokens)
                continue
            if kind == "model_change":
                model = _text(row.get("modelId")) or model
                continue
            if kind != "message":
                continue
            message = row.get("message")
            if not isinstance(message, dict):
                continue
            role = message.get("role")
            if role == "user":
                text = _content_text(message.get("content"))
                if text:
                    item["user_messages"] += 1
                    item["messages"] += 1
                    first_user = first_user or text
            elif role == "assistant":
                item["assistant_messages"] += 1
                item["messages"] += 1
                model = _text(message.get("model")) or model
                content = message.get("content")
                if isinstance(content, list):
                    for part in content:
                        if not isinstance(part, dict) or part.get("type") != "toolCall":
                            continue
                        name = _text(part.get("name"))
                        if not name:
                            continue
                        item["tools"][name] += 1
                        item["tool_calls"] += 1
                        day = _day(row.get("timestamp"))
                        if day:
                            item["tool_days"][f"{name}|{day}"] += 1
                        skill = _skill(name, part.get("arguments"))
                        if skill:
                            item["skills"][skill] += 1
        item["title"] = _title(first_user, f"Pi 会话 {item['session_id'][:8]}")
        item["project"] = Path(item["cwd"]).name if item["cwd"] else "未分组"
        item["models"] = [model] if model else []
        return item


_CACHE_VERSION = 2
_CACHE_TTL_SECONDS = 86400
# (home, cache_path) -> scanned sessions. Keeps tests and alternate data
# directories isolated instead of one process-wide snapshot.
_MEMORY: dict[tuple[str, str], list[dict[str, Any]]] = {}


def default_cache_path() -> Path:
    from apps.runtime_paths import user_data_dir

    return user_data_dir() / "cache" / "session-metadata.json"


def _resolve(cache_path: Path | None, home: Path | None) -> tuple[Path, Path]:
    return (
        Path(home or Path.home()).expanduser(),
        Path(cache_path) if cache_path is not None else default_cache_path(),
    )


def _load_cache(path: Path, home: Path) -> list[dict[str, Any]] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("version") != _CACHE_VERSION:
        return None
    if payload.get("home") != str(home):
        return None
    scanned_at = int(payload.get("scanned_at") or 0)
    if time.time() - scanned_at > _CACHE_TTL_SECONDS:
        return None
    sessions = payload.get("sessions")
    return sessions if isinstance(sessions, list) else None


def _save_cache(path: Path, home: Path, sessions: list[dict[str, Any]]) -> None:
    payload = {
        "version": _CACHE_VERSION,
        "home": str(home),
        "scanned_at": int(time.time()),
        "sessions": sessions,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        staging = path.with_suffix(path.suffix + ".tmp")
        staging.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        staging.replace(path)
    except OSError:
        pass


def scan_session_metadata(
    home: Path | None = None,
    cache_path: Path | None = None,
) -> list[dict[str, Any]]:
    resolved_home, resolved_cache = _resolve(cache_path, home)
    sessions = SessionMetadataScanner(resolved_home).scan()
    _MEMORY[(str(resolved_home), str(resolved_cache))] = sessions
    _save_cache(resolved_cache, resolved_home, sessions)
    return sessions


def cached_session_metadata(
    cache_path: Path | None = None,
    *,
    home: Path | None = None,
) -> list[dict[str, Any]] | None:
    resolved_home, resolved_cache = _resolve(cache_path, home)
    key = (str(resolved_home), str(resolved_cache))
    if key in _MEMORY:
        return _MEMORY[key]
    sessions = _load_cache(resolved_cache, resolved_home)
    if sessions is not None:
        _MEMORY[key] = sessions
    return sessions


__all__ = [
    "SessionMetadataScanner",
    "cached_session_metadata",
    "default_cache_path",
    "scan_session_metadata",
]
