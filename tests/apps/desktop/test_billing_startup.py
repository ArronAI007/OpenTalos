"""Desktop gateway environment enables billing gate by default (017 H-1)."""

from __future__ import annotations

from pathlib import Path

from apps.desktop.config import DesktopConfig


def _config(tmp_path: Path) -> DesktopConfig:
    next_bin = tmp_path / "apps" / "web" / "node_modules" / ".bin" / "next"
    next_bin.parent.mkdir(parents=True, exist_ok=True)
    next_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    next_bin.chmod(0o755)
    return DesktopConfig.from_env(root=tmp_path, env={"OPENTALOS_DESKTOP_WEB_MODE": "dev"})


def test_gateway_environment_enables_billing_by_default(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OPENTALOS_BILLING_ENABLED", raising=False)
    environment = _config(tmp_path).gateway_environment()
    assert environment["OPENTALOS_BILLING_ENABLED"] == "1"
    monkeypatch.setenv("OPENTALOS_BILLING_ENABLED", "0")
    assert _config(tmp_path).gateway_environment()["OPENTALOS_BILLING_ENABLED"] == "0"
