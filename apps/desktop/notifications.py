"""Native desktop notifications with safe, bounded text (015 T077)."""

from __future__ import annotations

import re
import subprocess
import sys

MAX_NOTIFICATION_LEN = 200
MAX_TITLE_LEN = 80

_CREDENTIAL_URL = re.compile(r"://[^/@\s]+@")
_CREDENTIAL_KV = re.compile(r"(?i)(password|passphrase|token|secret|authorization)\s*[=:]\s*\S+")


def sanitize_notification_text(text: str, limit: int = MAX_NOTIFICATION_LEN) -> str:
    """Strip credential-looking fragments, collapse newlines, and truncate."""
    cleaned = _CREDENTIAL_URL.sub("://***@", str(text or ""))
    cleaned = _CREDENTIAL_KV.sub(r"\1=***", cleaned)
    cleaned = cleaned.replace("\r", " ").replace("\n", " ").strip()
    return cleaned[:limit]


def _applescript(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _command(platform_name: str, title: str, body: str) -> list[str] | None:
    if platform_name == "darwin":
        script = f"display notification {_applescript(body)} with title {_applescript(title)}"
        return ["osascript", "-e", script]
    if platform_name.startswith("linux"):
        return ["notify-send", title, body]
    return None


def notify(
    title: str,
    body: str,
    *,
    platform_name: str | None = None,
    runner=None,
) -> dict:
    """Send one native notification; returns {ok} and never raises."""
    title_text = sanitize_notification_text(title, MAX_TITLE_LEN)
    body_text = sanitize_notification_text(body)
    command = _command(platform_name or sys.platform, title_text, body_text)
    if command is None:
        return {"ok": False, "error": "notifications are not supported on this platform"}
    run = runner or subprocess.run
    try:
        run(command)
    except Exception:  # noqa: BLE001 - notification must never break callers
        return {"ok": False, "error": "notification command failed"}
    return {"ok": True}
