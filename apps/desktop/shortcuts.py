"""Global shortcut registration for the quick panel (015 US1/T022).

pynput is an optional desktop extra: when it is missing the manager reports
`unavailable` so the settings UI can explain why instead of pretending the
shortcut works.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from model_platform.app_settings import validate_shortcut

_SPECIAL = {
    "space": "<space>",
    "enter": "<enter>",
    "tab": "<tab>",
    "esc": "<esc>",
    "up": "<up>",
    "down": "<down>",
    "left": "<left>",
    "right": "<right>",
}
_MODIFIERS = {"cmd": "<cmd>", "ctrl": "<ctrl>", "alt": "<alt>", "shift": "<shift>"}


class ShortcutError(ValueError):
    """Raised when a shortcut string cannot be turned into a hotkey."""


def canonical_hotkey(value: str) -> str:
    """Translate `cmd+shift+space` into pynput's `<cmd>+<shift>+<space>`."""
    try:
        validate_shortcut(value)
    except Exception as error:  # noqa: BLE001 - re-raised with a desktop-specific type
        raise ShortcutError(str(error)) from error
    parts = value.lower().split("+")
    if len(parts) < 2:
        raise ShortcutError("shortcut needs at least one modifier and a key")
    modifiers = [_MODIFIERS[part] for part in parts[:-1]]
    key = parts[-1]
    if key in _SPECIAL:
        return "+".join([*modifiers, _SPECIAL[key]])
    if key.startswith("f") and key[1:].isdigit():
        return "+".join([*modifiers, f"<{key}>"])
    return "+".join([*modifiers, key])


def _pynput_factory(mapping: dict[str, Callable[[], None]]) -> Any:
    from pynput.keyboard import GlobalHotKeys

    return GlobalHotKeys(mapping)


class ShortcutManager:
    """Owns zero or one registered global hotkey at a time."""

    def __init__(
        self,
        callback: Callable[[], None],
        *,
        factory: Callable[[dict[str, Callable[[], None]]], Any] | None = None,
        status_sink: Callable[[str], None] | None = None,
    ) -> None:
        self._callback = callback
        self._factory = factory or _pynput_factory
        self._status_sink = status_sink
        self._hotkeys: Any | None = None

    def _report(self, status: str) -> None:
        if self._status_sink is not None:
            try:
                self._status_sink(status)
            except Exception:  # noqa: BLE001 - status reporting must never break the app
                pass

    def stop(self) -> None:
        if self._hotkeys is not None:
            try:
                self._hotkeys.stop()
            except Exception:  # noqa: BLE001
                pass
            self._hotkeys = None

    def apply(self, value: str) -> dict:
        self.stop()
        if not value:
            self._report("unset")
            return {"ok": True, "status": "unset"}
        try:
            canonical = canonical_hotkey(value)
        except ShortcutError as error:
            self._report("conflict")
            return {"ok": False, "status": "conflict", "error": str(error)}
        try:
            hotkeys = self._factory({canonical: self._callback})
            hotkeys.start()
        except ImportError as error:
            self._report("unavailable")
            return {"ok": False, "status": "unavailable", "error": str(error)}
        except Exception as error:  # noqa: BLE001 - conflicts surface as exceptions
            self._report("conflict")
            return {"ok": False, "status": "conflict", "error": str(error)}
        self._hotkeys = hotkeys
        self._report("ok")
        return {"ok": True, "status": "ok"}


_manager: ShortcutManager | None = None


def configure(
    callback: Callable[[], None],
    *,
    status_sink: Callable[[str], None] | None = None,
) -> ShortcutManager:
    """Create the process-wide manager used by the desktop bridge."""
    global _manager
    _manager = ShortcutManager(callback, status_sink=status_sink)
    return _manager


def apply_shortcut(value: str) -> dict:
    if _manager is None:
        return {"ok": False, "status": "unavailable", "error": "桌面端未启用快捷键"}
    return _manager.apply(value)


def stop_shortcuts() -> None:
    if _manager is not None:
        _manager.stop()
