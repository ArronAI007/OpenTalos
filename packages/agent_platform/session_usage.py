"""Read token usage from coding agents' own session files.

OpenTalos Gateway only sees calls that go through it. Codex, Claude Code and
Pi also write their own session logs when they call providers directly. Magpie
counts both sources; this scanner turns those local logs into the same ledger
rows so Usage can show "not through Gateway" calls too.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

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


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _local_time(value: str | None, path: Path) -> str:
    if value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone().strftime("%Y-%m-%dT%H:%M:%S.%f")
        except ValueError:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%dT%H:%M:%S.%f")


def _epoch_time(value: Any, path: Path, fallback: float) -> str:
    try:
        number = float(value)
        if number > 10_000_000_000:
            number /= 1000
        return datetime.fromtimestamp(number).strftime("%Y-%m-%dT%H:%M:%S.%f")
    except (TypeError, ValueError, OSError):
        return _local_time(None, path, fallback)


def _provider(model: str, source: str) -> str:
    name = model.lower()
    if name.startswith("claude"):
        return "anthropic"
    if name.startswith(("gpt", "o1", "o3", "o4", "codex")):
        return "openai"
    if "deepseek" in name:
        return "deepseek"
    if "gemini" in name:
        return "google"
    if "grok" in name:
        return "xai"
    if "qwen" in name:
        return "qwen"
    return source


def _session_id(path: Path) -> str:
    match = _SESSION_UUID.search(str(path))
    if match:
        return match.group(1).lower()
    return hashlib.sha1(str(path).encode()).hexdigest()[:16]


class SessionUsageScanner:
    """Scan local Codex/Claude/Pi session files into usage ledger rows."""

    def __init__(self, home: Path | None = None) -> None:
        self.home = Path(home or Path.home()).expanduser()
        self._cache: dict[str, tuple[int, int, list[dict[str, Any]]]] = {}

    def scan(self, *, only_changed: bool = False) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for source, paths, parser in (
            ("codex", self._codex_paths(), self._codex_rows),
            ("claude", self._claude_paths(), self._claude_rows),
            ("pi", self._pi_paths(), self._pi_rows),
            ("dsh", self._files(self.home / ".dsh" / "sessions", "*.jsonl.zstd"), self._dsh_rows),
            ("workbuddy", self._files(self.home / ".workbuddy" / "projects", "*.jsonl"), self._workbuddy_rows),
        ):
            for path in paths:
                try:
                    stat = path.stat()
                except OSError:
                    continue
                key = str(path)
                cached = self._cache.get(key)
                if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
                    if not only_changed:
                        rows.extend(cached[2])
                    continue
                try:
                    parsed = parser(path)
                except OSError:
                    continue
                self._cache[key] = (stat.st_mtime_ns, stat.st_size, parsed)
                rows.extend(parsed)
        return rows

    def _codex_paths(self) -> list[Path]:
        root = self.home / ".codex"
        paths = self._files(root / "sessions", "*.jsonl")
        paths.extend(self._files(root / "archived_sessions", "*.jsonl"))
        return paths

    def _claude_paths(self) -> list[Path]:
        return self._files(self.home / ".claude" / "projects", "*.jsonl")

    def _pi_paths(self) -> list[Path]:
        return self._files(self.home / ".pi" / "agent" / "sessions", "*.jsonl")

    @staticmethod
    def _files(root: Path, pattern: str) -> list[Path]:
        if not root.is_dir():
            return []
        return sorted((path for path in root.rglob(pattern) if path.is_file()), key=lambda path: path.stat().st_mtime, reverse=True)

    def _codex_rows(self, path: Path) -> list[dict[str, Any]]:
        session_id = _session_id(path)
        rows: list[dict[str, Any]] = []
        model: str | None = None
        effort: str | None = None
        previous_total: dict[str, int] | None = None
        for row in _json_lines(path):
            kind = row.get("type")
            payload = row.get("payload")
            if not isinstance(payload, dict):
                continue
            if kind == "turn_context":
                model = _text(payload.get("model")) or model
                effort = _text(payload.get("effort")) or effort
                continue
            if kind == "event_msg" and payload.get("type") == "task_complete":
                if rows:
                    rows[-1]["duration_ms"] = _int(payload.get("duration"))
                    rows[-1]["ttft_ms"] = _int(payload.get("first_token")) or None
                continue
            if kind != "event_msg" or payload.get("type") != "token_count":
                continue
            info = payload.get("info")
            if not isinstance(info, dict):
                continue
            usage = info.get("last_token_usage")
            if not isinstance(usage, dict):
                total = info.get("total_token_usage")
                if not isinstance(total, dict):
                    continue
                current = {
                    "input_tokens": _int(total.get("input_tokens")),
                    "cached_input_tokens": _int(total.get("cached_input_tokens")),
                    "cache_write_input_tokens": _int(total.get("cache_write_input_tokens")),
                    "output_tokens": _int(total.get("output_tokens")),
                    "reasoning_output_tokens": _int(total.get("reasoning_output_tokens")),
                }
                if previous_total is None:
                    usage = current
                    previous_total = current
                else:
                    usage = {
                        key: max(0, current[key] - previous_total.get(key, 0))
                        for key in current
                    }
                    previous_total = current
            cached_tokens = _int(usage.get("cached_input_tokens"))
            cache_write_tokens = _int(usage.get("cache_write_input_tokens"))
            input_tokens = max(
                0, _int(usage.get("input_tokens")) - cached_tokens - cache_write_tokens
            )
            output_tokens = _int(usage.get("output_tokens"))
            if input_tokens + output_tokens + cached_tokens <= 0:
                continue
            resolved = model or "codex"
            rows.append(
                self._row(
                    source="codex",
                    session_id=session_id,
                    timestamp=_local_time(_text(row.get("timestamp")), path),
                    model=resolved,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cached_tokens=cached_tokens,
                    cache_write_tokens=cache_write_tokens,
                    reasoning_tokens=_int(usage.get("reasoning_output_tokens")),
                    reasoning_effort=effort,
                    duration_ms=_int(payload.get("duration")) or None,
                )
            )
        return rows

    def _claude_rows(self, path: Path) -> list[dict[str, Any]]:
        session_id = _session_id(path)
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for row in _json_lines(path):
            if row.get("type") != "assistant":
                continue
            message = row.get("message")
            if not isinstance(message, dict):
                continue
            usage = message.get("usage")
            if not isinstance(usage, dict):
                continue
            message_id = _text(message.get("id")) or _text(row.get("uuid")) or _text(row.get("requestId"))
            if message_id:
                if message_id in seen:
                    continue
                seen.add(message_id)
            input_tokens = _int(usage.get("input_tokens"))
            output_tokens = _int(usage.get("output_tokens"))
            if input_tokens + output_tokens <= 0:
                continue
            details = usage.get("output_tokens_details")
            reasoning_tokens = _int(details.get("thinking_tokens")) if isinstance(details, dict) else 0
            rows.append(
                self._row(
                    source="claude",
                    session_id=session_id,
                    timestamp=_local_time(_text(row.get("timestamp")), path),
                    model=_text(message.get("model")) or "claude",
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cached_tokens=_int(usage.get("cache_read_input_tokens")),
                    cache_write_tokens=_int(usage.get("cache_creation_input_tokens")),
                    reasoning_tokens=reasoning_tokens,
                    duration_ms=_int(row.get("durationMs") or message.get("durationMs")) or None,
                )
            )
        return rows

    def _pi_rows(self, path: Path) -> list[dict[str, Any]]:
        session_id = _session_id(path)
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        model: str | None = None
        for row in _json_lines(path):
            if row.get("type") == "compaction":
                usage = row.get("usage")
                if not isinstance(usage, dict):
                    continue
                cached = _int(usage.get("cacheRead"))
                cache_write = _int(usage.get("cacheWrite"))
                cost = usage.get("cost")
                cost_usd = _float(cost.get("total")) if isinstance(cost, dict) else 0.0
                rows.append(
                    self._row(
                        source="pi",
                        session_id=session_id,
                        timestamp=_local_time(_text(row.get("timestamp")), path),
                        model=model or "pi",
                        input_tokens=_int(usage.get("input")),
                        output_tokens=_int(usage.get("output")),
                        cached_tokens=cached,
                        cache_write_tokens=cache_write,
                        reasoning_tokens=_int(usage.get("reasoning")),
                        cost_usd=cost_usd,
                        duration_ms=None,
                    )
                )
                continue
            if row.get("type") != "message":
                continue
            message = row.get("message")
            if not isinstance(message, dict) or message.get("role") != "assistant":
                continue
            usage = message.get("usage")
            if not isinstance(usage, dict):
                continue
            model = _text(message.get("model")) or model
            message_id = _text(row.get("id"))
            if message_id:
                if message_id in seen:
                    continue
                seen.add(message_id)
            cached = _int(usage.get("cacheRead"))
            cache_write = _int(usage.get("cacheWrite"))
            input_tokens = _int(usage.get("input"))
            output_tokens = _int(usage.get("output"))
            if input_tokens + output_tokens + cached + cache_write <= 0:
                continue
            cost = usage.get("cost")
            cost_usd = _float(cost.get("total")) if isinstance(cost, dict) else 0.0
            rows.append(
                self._row(
                    source="pi",
                    session_id=session_id,
                    timestamp=_local_time(_text(row.get("timestamp")), path),
                    model=_text(message.get("model")) or "pi",
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cached_tokens=cached,
                    cache_write_tokens=cache_write,
                    reasoning_tokens=_int(usage.get("reasoning")),
                    cost_usd=cost_usd,
                    duration_ms=_int(message.get("durationMs") or row.get("durationMs")) or None,
                )
            )
        return rows

    def _dsh_rows(self, path: Path) -> list[dict[str, Any]]:
        session_id = _session_id(path)
        rows: list[dict[str, Any]] = []
        model = "dsh"
        for row in _json_lines(path):
            kind = row.get("type")
            if kind == "session":
                model = _text((row.get("data") or {}).get("model")) or model
                continue
            if kind != "assistant/message":
                continue
            data = row.get("data")
            if not isinstance(data, dict):
                continue
            usage = data.get("usage")
            if not isinstance(usage, dict):
                continue
            message = data.get("message")
            source = message.get("source") if isinstance(message, dict) else None
            if isinstance(source, dict):
                model = _text(source.get("model")) or model
            rows.append(
                self._row(
                    source="dsh",
                    session_id=session_id,
                    timestamp=_epoch_time(row.get("time"), path, path.stat().st_mtime),
                    model=model,
                    input_tokens=_int(usage.get("inputTokens")),
                    output_tokens=_int(usage.get("outputTokens")),
                    cached_tokens=_int(usage.get("cacheReadTokens")),
                    cache_write_tokens=_int(usage.get("cacheWriteTokens")),
                    duration_ms=None,
                )
            )
        return rows

    def _workbuddy_rows(self, path: Path) -> list[dict[str, Any]]:
        session_id = _session_id(path)
        rows: list[dict[str, Any]] = []
        model = "workbuddy"
        for row in _json_lines(path):
            if row.get("type") != "message" or row.get("role") != "assistant":
                continue
            provider = row.get("providerData")
            if not isinstance(provider, dict):
                continue
            model = _text(provider.get("model")) or model
            usage = provider.get("rawUsage")
            if not isinstance(usage, dict):
                continue
            details = usage.get("prompt_tokens_details")
            cached = _int(details.get("cached_tokens")) if isinstance(details, dict) else 0
            cached = cached or _int(usage.get("prompt_cache_hit_tokens"))
            prompt = _int(usage.get("prompt_tokens"))
            rows.append(
                self._row(
                    source="workbuddy",
                    session_id=session_id,
                    timestamp=_epoch_time(row.get("timestamp"), path, path.stat().st_mtime),
                    model=model,
                    input_tokens=max(0, prompt - cached),
                    output_tokens=_int(usage.get("completion_tokens")),
                    cached_tokens=cached,
                    reasoning_tokens=_int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens")) if isinstance(usage.get("completion_tokens_details"), dict) else 0,
                    duration_ms=None,
                )
            )
        return rows

    def _row(
        self,
        *,
        source: str,
        session_id: str,
        timestamp: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cached_tokens: int = 0,
        cache_write_tokens: int = 0,
        reasoning_tokens: int = 0,
        reasoning_effort: str | None = None,
        cost_usd: float = 0.0,
        duration_ms: int | None = None,
        ttft_ms: int | None = None,
    ) -> dict[str, Any]:
        label = _SOURCE_LABELS[source]
        provider = _provider(model, source)
        digest = hashlib.sha1(
            "|".join(
                [
                    source,
                    session_id,
                    timestamp,
                    model,
                    str(input_tokens),
                    str(output_tokens),
                    str(cached_tokens),
                    str(cache_write_tokens),
                ]
            ).encode()
        ).hexdigest()[:32]
        return {
            "id": f"session-{digest}",
            "created_at": timestamp,
            "model_requested": model,
            "model_resolved": model,
            "provider": provider,
            "account_name": label,
            "client_name": label,
            "session_id": session_id,
            "duration_ms": int(duration_ms or 0),
            "ttft_ms": ttft_ms,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cached_tokens": cached_tokens,
            "cache_write_tokens": cache_write_tokens,
            "reasoning_tokens": reasoning_tokens,
            "reasoning_effort": reasoning_effort,
            "cost_usd": cost_usd,
            "cost_currency": "USD",
        }


def _float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


__all__ = ["SessionUsageScanner"]
