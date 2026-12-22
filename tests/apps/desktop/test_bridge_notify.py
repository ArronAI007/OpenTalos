"""Desktop notification contract (015 T074)."""

from __future__ import annotations

from apps.desktop import notifications
from apps.desktop.bridge import DesktopBridge


def test_notification_text_is_truncated_and_credentials_scrubbed() -> None:
    long_body = "x" * 400 + " https://user:secret@example.com/path"
    cleaned = notifications.sanitize_notification_text(long_body)
    assert len(cleaned) <= notifications.MAX_NOTIFICATION_LEN
    assert "secret" not in cleaned
    assert "user" not in cleaned


def test_notify_invokes_platform_runner(monkeypatch) -> None:
    calls: list[list[str]] = []
    result = notifications.notify(
        "标题", "正文", platform_name="darwin", runner=lambda command: calls.append(command)
    )
    assert result["ok"] is True
    assert calls and calls[0][0] == "osascript"


def test_notify_reports_unavailable_when_runner_fails() -> None:
    def failing(_command):
        raise FileNotFoundError("missing")

    result = notifications.notify("t", "b", platform_name="darwin", runner=failing)
    assert result["ok"] is False
    assert result["error"]


def test_bridge_notify_validates_types_and_delegates() -> None:
    bridge = DesktopBridge()
    bad = bridge.notify(123, "body")  # type: ignore[arg-type]
    assert bad["ok"] is False
    sent: list[tuple[str, str]] = []

    def fake_notify(title: str, body: str) -> dict:
        sent.append((title, body))
        return {"ok": True}

    original = notifications.notify
    notifications.notify = fake_notify  # type: ignore[assignment]
    try:
        result = bridge.notify("T", "y" * 500)
    finally:
        notifications.notify = original  # type: ignore[assignment]
    assert result["ok"] is True
    assert sent == [("T", "y" * 500)]
