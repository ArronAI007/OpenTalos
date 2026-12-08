"""CLI quota/settings/profile commands."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore

ROOT = Path(__file__).resolve().parents[2]


def _run(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "OPENTALOS_DATA_DIR": str(tmp_path)}
    return subprocess.run(
        [sys.executable, "-m", "apps.cli", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_settings_get_set_and_quota(tmp_path: Path) -> None:
    store = ControlPlaneStore(tmp_path / "chat.db")
    AppSettingsStore(store).update({"theme": "dark"})
    assert _run(tmp_path, "settings", "get", "theme").stdout.strip() == "dark"
    assert _run(tmp_path, "settings", "set", "day_start", "6").returncode == 0
    assert AppSettingsStore(store).get()["day_start"] == 6
    assert _run(tmp_path, "settings", "set", "theme", "neon").returncode == 2
    quota = _run(tmp_path, "quota", "--json")
    assert json.loads(quota.stdout)["quota"] == []


def test_profile_save_and_list(tmp_path: Path) -> None:
    assert _run(tmp_path, "profile", "save", "work").returncode == 0
    listing = _run(tmp_path, "profile", "list", "--json")
    names = [item["name"] for item in json.loads(listing.stdout)["profiles"]]
    assert names == ["work"]
