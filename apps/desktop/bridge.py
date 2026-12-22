"""Native desktop bridge for operations a WebView cannot do itself."""

from __future__ import annotations

import urllib.request
from pathlib import Path

from apps.desktop import notifications, shortcuts
from apps.desktop.platform_actions import apply as apply_desktop_setting
from apps.desktop.platform_actions import capabilities

class DesktopBridge:
    def capabilities(self) -> dict:
        """Which desktop-bound settings this machine can apply (015 T012)."""
        return capabilities()

    def apply_desktop_setting(self, key: str, value) -> dict:
        """Apply a lifecycle/dock/sleep setting in the desktop process (T030)."""
        if not isinstance(key, str):
            return {"ok": False, "reason": "key must be a string"}
        return apply_desktop_setting(key, value)

    def set_shortcut(self, value: str) -> dict:
        """Register (or clear) the quick-panel shortcut (015 T023/T026)."""
        if not isinstance(value, str):
            return {"ok": False, "status": "conflict", "error": "shortcut must be a string"}
        return shortcuts.apply_shortcut(value)

    def notify(self, title: str, body: str) -> dict:
        """Send a native notification for background events (015 T077)."""
        if not isinstance(title, str) or not isinstance(body, str):
            return {"ok": False, "error": "title and body must be strings"}
        return notifications.notify(title, body)

    def _save_bytes(self, payload: bytes, filename: str) -> dict:
        try:
            import webview

            window = webview.windows[0] if webview.windows else None
            if window is None:
                return {"saved": None, "error": "window not ready"}
            target = window.create_file_dialog(
                webview.SAVE_DIALOG,
                save_filename=filename or "export.csv",
            )
            if not target:
                return {"saved": None, "cancelled": True}
            path = target[0] if isinstance(target, (list, tuple)) else target
            Path(path).write_bytes(payload)
            return {"saved": str(path)}
        except Exception as error:  # noqa: BLE001
            return {"saved": None, "error": str(error)}

    def save_usage_csv(self, url: str, filename: str = "opentalos-usage.csv") -> dict:
        if not isinstance(url, str) or not url.startswith(("http://127.0.0.1:", "http://localhost:")):
            return {"saved": None, "error": "invalid export URL"}
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                payload = response.read()
        except Exception as error:  # noqa: BLE001
            return {"saved": None, "error": str(error)}
        return self._save_bytes(payload, filename or "opentalos-usage.csv")

    def save_text_file(self, content: str, filename: str = "export.csv") -> dict:
        """Save text produced in the webview (e.g. evaluation CSV) via a native
        save dialog. WKWebView does not support blob-anchor downloads, so this
        is how the desktop shell exports generated tables."""
        if not isinstance(content, str):
            return {"saved": None, "error": "content must be a string"}
        payload = content.encode("utf-8")
        if len(payload) > 50 * 1024 * 1024:
            return {"saved": None, "error": "file is too large to export"}
        safe_name = Path(str(filename or "export.csv")).name or "export.csv"
        return self._save_bytes(payload, safe_name)
