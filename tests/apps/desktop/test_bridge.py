"""Desktop JS bridge: CSV save path handling (011 CSV export contract)."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from apps.desktop.bridge import DesktopBridge


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self._payload


@pytest.fixture
def fake_webview(monkeypatch):
    """Install a fake `webview` module so the dialog can be driven in tests."""
    module = types.SimpleNamespace()
    module.SAVE_DIALOG = "save"
    module.windows = []

    def install(window) -> None:
        module.windows = [window]
        monkeypatch.setitem(sys.modules, "webview", module)

    return module, install


def test_rejects_non_local_urls() -> None:
    result = DesktopBridge().save_usage_csv("https://evil.example/usage.csv")
    assert result == {"saved": None, "error": "invalid export URL"}


def test_writes_the_downloaded_csv(monkeypatch, tmp_path: Path, fake_webview) -> None:
    module, install = fake_webview
    target = tmp_path / "usage.csv"

    class Window:
        def create_file_dialog(self, kind, save_filename=None):
            assert kind == "save"
            assert save_filename == "opentalos-usage.csv"
            return str(target)

    install(Window())
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda url, timeout=None: _FakeResponse(b"id,total\n1,1170\n"),
    )

    result = DesktopBridge().save_usage_csv(
        "http://127.0.0.1:8400/api/model-control/usage.csv"
    )

    assert result == {"saved": str(target)}
    assert target.read_bytes() == b"id,total\n1,1170\n"


def test_reports_cancelled_dialog(monkeypatch, fake_webview) -> None:
    module, install = fake_webview

    class Window:
        def create_file_dialog(self, kind, save_filename=None):
            return None

    install(Window())
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda url, timeout=None: _FakeResponse(b"id\n"),
    )

    result = DesktopBridge().save_usage_csv(
        "http://127.0.0.1:8400/api/model-control/usage.csv"
    )

    assert result == {"saved": None, "cancelled": True}


def test_reports_window_not_ready(monkeypatch, fake_webview) -> None:
    module, install = fake_webview
    install(None)
    module.windows = []
    monkeypatch.setitem(sys.modules, "webview", module)
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda url, timeout=None: _FakeResponse(b"id\n"),
    )

    result = DesktopBridge().save_usage_csv(
        "http://127.0.0.1:8400/api/model-control/usage.csv"
    )

    assert result == {"saved": None, "error": "window not ready"}


def test_save_text_file_writes_csv_via_native_dialog(fake_webview, tmp_path: Path) -> None:
    module, install = fake_webview
    target = tmp_path / "eval-matrix.csv"

    class Window:
        def create_file_dialog(self, kind, save_filename=None):
            assert kind == "save"
            assert save_filename == "eval-matrix.csv"
            return str(target)

    install(Window())
    result = DesktopBridge().save_text_file("\ufeffBenchmark,分数\nMMLU,100.0", "eval-matrix.csv")

    assert result == {"saved": str(target)}
    assert target.read_text(encoding="utf-8") == "\ufeffBenchmark,分数\nMMLU,100.0"


def test_save_text_file_strips_path_components_from_filename(fake_webview, tmp_path: Path) -> None:
    module, install = fake_webview
    target = tmp_path / "x.csv"
    seen: list[str] = []

    class Window:
        def create_file_dialog(self, kind, save_filename=None):
            seen.append(save_filename)
            return str(target)

    install(Window())
    DesktopBridge().save_text_file("data", "../etc/passwd")
    assert seen == ["passwd"]


def test_save_text_file_validates_content_and_window(fake_webview) -> None:
    module, install = fake_webview
    install(None)
    module.windows = []
    assert DesktopBridge().save_text_file(123, "a.csv") == {
        "saved": None,
        "error": "content must be a string",
    }
    assert DesktopBridge().save_text_file("data", "a.csv") == {
        "saved": None,
        "error": "window not ready",
    }
