"""Transactional release metadata and SQLite backup before schema migration."""

from __future__ import annotations

import datetime
import json
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any, Callable


class DowngradeBlockedError(RuntimeError):
    """Raised when an older application would open a newer data schema."""


class ReleaseMetadataStore:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.metadata_path = self.data_dir / "release.json"
        self.backup_dir = self.data_dir / "backups"

    def prepare(
        self,
        *,
        app_version: str,
        schema_version: int,
        platform_name: str,
        migrate: Callable[[sqlite3.Connection, int, int], None] | None = None,
    ) -> dict[str, Any]:
        previous = self.read()
        previous_schema = int(previous.get("schema_version", 0)) if previous else 0
        if previous_schema > schema_version:
            raise DowngradeBlockedError(
                f"data uses newer data schema {previous_schema}; this app supports"
                f" schema {schema_version} (upgrade OpenTalos to open this data)"
            )

        backup_path: str | None = None
        database = self.data_dir / "chat.db"
        needs_migration = previous is not None and previous_schema < schema_version
        if needs_migration and database.is_file():
            backup_path = str(self._backup_database(database, previous_schema, schema_version))
            self._verify_backup(Path(backup_path))
            if migrate is not None:
                connection = sqlite3.connect(database)
                try:
                    connection.execute("BEGIN IMMEDIATE")
                    migrate(connection, previous_schema, schema_version)
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
                finally:
                    connection.close()

        metadata = {
            "app_version": app_version,
            "schema_version": schema_version,
            "platform": platform_name,
            "updated_at": _now(),
        }
        if backup_path:
            metadata["backup_path"] = backup_path
        elif previous and previous.get("backup_path"):
            metadata["backup_path"] = previous["backup_path"]
        _atomic_json(self.metadata_path, metadata)
        return metadata

    def _verify_backup(self, path: Path) -> None:
        if not path.is_file():
            raise RuntimeError("migration backup was not created")
        try:
            with sqlite3.connect(path) as connection:
                row = connection.execute("PRAGMA quick_check").fetchone()
        except sqlite3.Error as error:
            raise RuntimeError(f"migration backup is unreadable: {error}") from error
        if not row or str(row[0]).lower() != "ok":
            raise RuntimeError("migration backup failed integrity check")

    def read(self) -> dict[str, Any] | None:
        try:
            payload = json.loads(self.metadata_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"cannot read release metadata: {error}") from error
        if not isinstance(payload, dict):
            raise RuntimeError("release metadata must be a JSON object")
        return payload

    def _backup_database(
        self,
        source: Path,
        from_schema: int,
        to_schema: int,
    ) -> Path:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.backup_dir / f"chat-schema-{from_schema}-to-{to_schema}-{stamp}.db"
        with sqlite3.connect(source) as source_db, sqlite3.connect(target) as target_db:
            source_db.backup(target_db)
        return target


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def ensure_schema_compatible(
    data_dir: Path, schema_version: int | None = None
) -> dict[str, Any] | None:
    """Raise DowngradeBlockedError when data is newer than this build."""
    if schema_version is None:
        from release_platform.version import CURRENT_DATA_SCHEMA_VERSION

        schema_version = CURRENT_DATA_SCHEMA_VERSION
    store = ReleaseMetadataStore(data_dir)
    metadata = store.read()
    if metadata is None:
        return None
    data_schema = int(metadata.get("schema_version", 0))
    if data_schema > int(schema_version):
        raise DowngradeBlockedError(
            f"data uses newer data schema {data_schema}; this app supports"
            f" schema {schema_version} (upgrade OpenTalos to open this data)"
        )
    return metadata


def startup_guard(data_dir: Path, schema_version: int | None = None) -> None:
    """Exit non-zero with a readable message when data is incompatible."""
    try:
        ensure_schema_compatible(data_dir, schema_version)
    except DowngradeBlockedError as error:
        import sys

        print(f"OpenTalos data migration error: {error}", file=sys.stderr)
        raise SystemExit(1) from error
