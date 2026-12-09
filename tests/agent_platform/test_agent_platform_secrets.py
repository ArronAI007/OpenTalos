import os
import sqlite3
from pathlib import Path

import pytest

from agent_platform.secrets import AgentSecretError
from agent_platform.store import AgentPlatformStore


def test_environment_library_item_is_encrypted_at_rest_and_masked_by_default(
    tmp_path: Path,
) -> None:
    database = tmp_path / "chat.db"
    store = AgentPlatformStore(database)
    item = store.create_library_item(
        kind="env",
        name="secrets",
        content="OPENAI_API_KEY=sk-plaintext\nREGION=us-east-1",
    )

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT content, content_encrypted FROM agent_platform_library_items"
            " WHERE id = ?",
            (item["id"],),
        ).fetchone()

    assert row is not None
    assert row[1] == 1
    assert "sk-plaintext" not in row[0]
    assert "OPENAI_API_KEY" not in row[0]
    assert store.get_library_item(item["id"])["content"] == (
        "OPENAI_API_KEY=sk-plaintext\nREGION=us-east-1"
    )
    public = store.get_library_item(item["id"], include_secret_content=False)
    assert public is not None
    assert public["content"] == "OPENAI_API_KEY=••••\nREGION=••••"
    assert public["metadata"]["secret"] is True
    assert public["metadata"]["env_keys"] == ["OPENAI_API_KEY", "REGION"]

    key_path = database.with_name(f"{database.name}.agent-secrets.key")
    assert key_path.is_file()
    if os.name != "nt":
        assert key_path.stat().st_mode & 0o777 == 0o600


def test_legacy_plaintext_library_item_migrates_on_open(tmp_path: Path) -> None:
    database = tmp_path / "chat.db"
    store = AgentPlatformStore(database)
    item = store.create_library_item(
        kind="env",
        name="legacy",
        content="TOKEN=legacy-secret",
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE agent_platform_library_items"
            " SET content = ?, content_encrypted = 0 WHERE id = ?",
            ("TOKEN=legacy-secret", item["id"]),
        )

    reopened = AgentPlatformStore(database)
    assert reopened.get_library_item(item["id"])["content"] == "TOKEN=legacy-secret"
    with sqlite3.connect(database) as connection:
        content, encrypted = connection.execute(
            "SELECT content, content_encrypted FROM agent_platform_library_items"
            " WHERE id = ?",
            (item["id"],),
        ).fetchone()
    assert encrypted == 1
    assert "legacy-secret" not in content


def test_pre_encryption_schema_adds_columns_and_migrates_existing_rows(
    tmp_path: Path,
) -> None:
    database = tmp_path / "chat.db"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            """
            CREATE TABLE agent_platform_library_items (
              id TEXT PRIMARY KEY,
              kind TEXT NOT NULL,
              name TEXT NOT NULL,
              content TEXT NOT NULL,
              metadata TEXT NOT NULL DEFAULT '{}',
              position INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              UNIQUE(kind, name)
            );
            CREATE TABLE agent_platform_backups (
              id TEXT PRIMARY KEY,
              agent_id TEXT NOT NULL,
              path TEXT NOT NULL,
              existed INTEGER NOT NULL,
              content BLOB,
              mode INTEGER,
              created_at TEXT NOT NULL
            );
            CREATE TABLE agent_platform_snapshots (
              id TEXT PRIMARY KEY,
              agent_id TEXT NOT NULL,
              path TEXT NOT NULL,
              existed INTEGER NOT NULL,
              content BLOB,
              mode INTEGER,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              UNIQUE(agent_id, path)
            );
            """
        )
        connection.execute(
            "INSERT INTO agent_platform_library_items"
            " (id, kind, name, content, metadata, position, created_at, updated_at)"
            " VALUES ('legacy', 'env', 'legacy', 'TOKEN=old-schema', '{}', 1,"
            " '2025-01-01', '2025-01-01')"
        )
        connection.execute(
            "INSERT INTO agent_platform_backups"
            " (id, agent_id, path, existed, content, mode, created_at)"
            " VALUES ('backup', 'codex', '/tmp/config', 1, ?, 384,"
            " '2025-01-01')",
            (b"backup-old-schema",),
        )

    store = AgentPlatformStore(database)

    assert store.get_library_item("legacy")["content"] == "TOKEN=old-schema"
    assert store.get_backup("backup")["content"] == b"backup-old-schema"
    with sqlite3.connect(database) as connection:
        library_content, library_encrypted = connection.execute(
            "SELECT content, content_encrypted FROM agent_platform_library_items"
            " WHERE id = 'legacy'"
        ).fetchone()
        backup_content, backup_encrypted = connection.execute(
            "SELECT content, content_encrypted FROM agent_platform_backups"
            " WHERE id = 'backup'"
        ).fetchone()
    assert library_encrypted == 1
    assert backup_encrypted == 1
    assert "old-schema" not in library_content
    assert b"old-schema" not in backup_content


def test_snapshots_and_backups_are_encrypted_at_rest(tmp_path: Path) -> None:
    database = tmp_path / "chat.db"
    config = tmp_path / "agent.toml"
    config.write_text('token = "snapshot-secret"\n', encoding="utf-8")
    store = AgentPlatformStore(database)

    snapshot = store.capture_snapshot("codex", config)
    backup = store.record_backup(
        "codex",
        config,
        before=b'previous = "backup-secret"\n',
    )

    with sqlite3.connect(database) as connection:
        snapshot_content, snapshot_encrypted = connection.execute(
            "SELECT content, content_encrypted FROM agent_platform_snapshots"
            " WHERE id = ?",
            (snapshot["id"],),
        ).fetchone()
        backup_content, backup_encrypted = connection.execute(
            "SELECT content, content_encrypted FROM agent_platform_backups"
            " WHERE id = ?",
            (backup["id"],),
        ).fetchone()

    assert snapshot_encrypted == 1
    assert backup_encrypted == 1
    assert b"snapshot-secret" not in snapshot_content
    assert b"backup-secret" not in backup_content
    assert store.get_snapshot("codex", str(config))["content"] == (
        b'token = "snapshot-secret"\n'
    )
    assert store.get_backup(backup["id"])["content"] == (
        b'previous = "backup-secret"\n'
    )


def test_missing_key_blocks_secret_reveal_but_allows_masked_listing(
    tmp_path: Path,
) -> None:
    database = tmp_path / "chat.db"
    store = AgentPlatformStore(database)
    item = store.create_library_item(
        kind="env",
        name="secrets",
        content="TOKEN=hidden",
    )
    database.with_name(f"{database.name}.agent-secrets.key").unlink()

    reopened = AgentPlatformStore(database)
    public = reopened.get_library_item(item["id"], include_secret_content=False)
    assert public is not None
    assert public["content"] == "TOKEN=••••"
    with pytest.raises(AgentSecretError, match="missing"):
        reopened.get_library_item(item["id"], include_secret_content=True)
