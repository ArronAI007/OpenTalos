"""Startup guard wiring for desktop/API/gateway (016 US6 T041)."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from apps.desktop import main as desktop_main
from apps.gateway.main import create_app as build_gateway_app
from release_platform.migrations import DowngradeBlockedError


def _seed_newer(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "release.json").write_text(
        json.dumps({"app_version": "9.9.9", "schema_version": 99, "platform": "darwin"}),
        encoding="utf-8",
    )


def test_desktop_entry_blocks_downgrade_non_zero(tmp_path: Path, monkeypatch, capsys) -> None:
    data_dir = tmp_path / "data"
    _seed_newer(data_dir)
    monkeypatch.setenv("OPENTALOS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("OPENTALOS_RESOURCE_ROOT", str(tmp_path))
    monkeypatch.setitem(sys.modules, "webview", types.ModuleType("webview"))
    code = desktop_main.main(["--no-services"])
    assert code == 1
    assert "99" in capsys.readouterr().err


def test_gateway_create_app_blocks_downgrade(tmp_path: Path, monkeypatch, capsys) -> None:
    data_dir = tmp_path / "data"
    _seed_newer(data_dir)
    monkeypatch.setenv("OPENTALOS_DB_PATH", str(data_dir / "chat.db"))

    with pytest.raises(SystemExit) as error:
        build_gateway_app()
    assert error.value.code == 1
    assert "99" in capsys.readouterr().err


def test_api_entry_uses_startup_guard() -> None:
    source = Path("apps/api/main.py").read_text(encoding="utf-8")
    assert "startup_guard(" in source
