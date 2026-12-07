"""Credential storage for sync providers (015 FR-035, T009)."""

from __future__ import annotations

import stat

import pytest

from sync_platform.store import SyncCredentialStore


def test_set_get_and_delete(tmp_path) -> None:
    store = SyncCredentialStore(tmp_path / "chat.db")
    store.set("sync_github_token", "ghp_secret")
    assert store.get("sync_github_token") == "ghp_secret"
    store.set("sync_github_token", "")
    assert store.get("sync_github_token") is None


def test_only_known_names_are_accepted(tmp_path) -> None:
    store = SyncCredentialStore(tmp_path / "chat.db")
    with pytest.raises(ValueError):
        store.set("password", "x")


def test_presence_never_returns_values(tmp_path) -> None:
    store = SyncCredentialStore(tmp_path / "chat.db")
    store.set("sync_webdav_password", "pw")
    presence = store.presence()
    assert presence["sync_webdav_password"] is True
    assert presence["sync_github_token"] is False
    assert "pw" not in repr(presence)


def test_database_is_private(tmp_path) -> None:
    path = tmp_path / "chat.db"
    SyncCredentialStore(path)
    mode = stat.S_IMODE(path.stat().st_mode)
    assert mode & 0o077 == 0
