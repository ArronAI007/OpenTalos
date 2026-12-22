"""Transactional migration, backup and downgrade safety (016 US6 T041)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from release_platform.migrations import (
    DowngradeBlockedError,
    ReleaseMetadataStore,
    ensure_schema_compatible,
    startup_guard,
)


def _seed(data_dir: Path, schema_version: int) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(data_dir / "chat.db") as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS original (id INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO original (id) VALUES (1)")
    (data_dir / "release.json").write_text(
        json.dumps(
            {
                "app_version": "0.1.8",
                "schema_version": schema_version,
                "platform": "darwin",
                "updated_at": "2026-12-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )


def test_successful_migration_creates_readable_backup(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    _seed(data_dir, 1)

    def migrate(connection: sqlite3.Connection, old: int, new: int) -> None:
        connection.execute("CREATE TABLE added (id INTEGER PRIMARY KEY)")

    metadata = ReleaseMetadataStore(data_dir).prepare(
        app_version="0.1.9", schema_version=2, platform_name="darwin", migrate=migrate
    )
    assert metadata["schema_version"] == 2
    assert metadata["backup_path"]
    backup = Path(metadata["backup_path"])
    assert backup.is_file()
    with sqlite3.connect(backup) as connection:
        assert connection.execute("SELECT COUNT(*) FROM original").fetchone()[0] == 1
        assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    with sqlite3.connect(data_dir / "chat.db") as connection:
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "added" in tables
    stored = json.loads((data_dir / "release.json").read_text())
    assert stored["schema_version"] == 2
    assert stored["backup_path"] == metadata["backup_path"]


def test_failed_migration_rolls_back_and_keeps_metadata(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    _seed(data_dir, 1)
    before = (data_dir / "release.json").read_text()

    def migrate(connection: sqlite3.Connection, old: int, new: int) -> None:
        connection.execute("CREATE TABLE half_migrated (id INTEGER PRIMARY KEY)")
        raise RuntimeError("boom mid-migration")

    with pytest.raises(RuntimeError, match="boom"):
        ReleaseMetadataStore(data_dir).prepare(
            app_version="0.1.9", schema_version=2, platform_name="darwin", migrate=migrate
        )
    with sqlite3.connect(data_dir / "chat.db") as connection:
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "half_migrated" not in tables
        assert connection.execute("SELECT COUNT(*) FROM original").fetchone()[0] == 1
    assert (data_dir / "release.json").read_text() == before


def test_downgrade_is_blocked_with_versions_in_message(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    _seed(data_dir, 5)
    with pytest.raises(DowngradeBlockedError) as error:
        ensure_schema_compatible(data_dir, 2)
    message = str(error.value)
    assert "5" in message and "2" in message
    with pytest.raises(DowngradeBlockedError):
        ReleaseMetadataStore(data_dir).prepare(
            app_version="0.1.9", schema_version=2, platform_name="darwin"
        )


def test_startup_guard_exits_non_zero_with_readable_message(tmp_path: Path, capsys) -> None:
    data_dir = tmp_path / "data"
    _seed(data_dir, 9)
    with pytest.raises(SystemExit) as error:
        startup_guard(data_dir, 3)
    assert error.value.code == 1
    assert "9" in capsys.readouterr().err
