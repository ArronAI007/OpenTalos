"""Global shortcut registration with conflict handling (015 T018)."""

from __future__ import annotations

import pytest

from apps.desktop.shortcuts import ShortcutError, ShortcutManager, canonical_hotkey


class FakeRegistry:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.calls: list[str] = []
        self.stopped = 0
        self.error = error

    def __call__(self, mapping):
        if self.error:
            raise self.error
        self.mapping = mapping
        return self

    def start(self) -> None:
        self.calls.append("start")

    def stop(self) -> None:
        self.stopped += 1


def test_canonical_hotkey_translates_modifiers_and_keys() -> None:
    assert canonical_hotkey("cmd+shift+space") == "<cmd>+<shift>+<space>"
    assert canonical_hotkey("ctrl+alt+k") == "<ctrl>+<alt>+k"
    assert canonical_hotkey("cmd+f5") == "<cmd>+<f5>"


def test_invalid_shortcut_raises() -> None:
    with pytest.raises(ShortcutError):
        canonical_hotkey("space")
    with pytest.raises(ShortcutError):
        canonical_hotkey("cmd+cmd+k")


def test_apply_registers_and_replaces_previous() -> None:
    registry = FakeRegistry()
    manager = ShortcutManager(lambda: None, factory=registry)
    assert manager.apply("cmd+shift+space")["status"] == "ok"
    assert manager.apply("cmd+alt+k")["status"] == "ok"
    assert registry.stopped == 1
    assert "<cmd>+<alt>+k" in registry.mapping


def test_empty_value_unregisters() -> None:
    registry = FakeRegistry()
    manager = ShortcutManager(lambda: None, factory=registry)
    manager.apply("cmd+k")
    result = manager.apply("")
    assert result == {"ok": True, "status": "unset"}
    assert registry.stopped == 1


def test_conflict_is_reported_without_crashing() -> None:
    manager = ShortcutManager(lambda: None, factory=FakeRegistry(error=RuntimeError("taken")))
    result = manager.apply("cmd+k")
    assert result["ok"] is False
    assert result["status"] == "conflict"
    assert "taken" in result["error"]


def test_missing_backend_reports_unavailable() -> None:
    manager = ShortcutManager(lambda: None, factory=FakeRegistry(error=ImportError("no pynput")))
    result = manager.apply("cmd+k")
    assert result["ok"] is False
    assert result["status"] == "unavailable"
