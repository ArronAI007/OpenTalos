"""Backup scopes collect and restore settings/providers/agents/library (015 T057)."""

from __future__ import annotations

from pathlib import Path

from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore
from sync_platform.scopes import apply_backup, collect_backup


def test_settings_scope_round_trip(tmp_path: Path) -> None:
    control = ControlPlaneStore(tmp_path / "chat.db")
    AppSettingsStore(control).update({"theme": "dark", "backup_scopes": "settings"})
    files = collect_backup(control, tmp_path / "data")
    assert set(files) == {"settings.json"}
    AppSettingsStore(control).update({"theme": "light"})
    assert apply_backup(control, tmp_path / "data", files) == ["settings"]
    assert AppSettingsStore(control).get()["theme"] == "dark"


def test_providers_are_restored_without_duplicates(tmp_path: Path) -> None:
    control = ControlPlaneStore(tmp_path / "chat.db")
    account = control.create_account(provider="openai", name="main", backend="openai-compatible", api_key="sk-x")
    AppSettingsStore(control).update({"backup_scopes": "providers"})
    files = collect_backup(control, tmp_path / "data")
    control.delete_account(account["id"])
    apply_backup(control, tmp_path / "data", files)
    apply_backup(control, tmp_path / "data", files)
    assert [item["name"] for item in control.list_accounts()] == ["main"]


def test_library_scope_rejects_traversal(tmp_path: Path) -> None:
    control = ControlPlaneStore(tmp_path / "chat.db")
    try:
        apply_backup(control, tmp_path / "data", {"library/../evil": b"x"})
    except ValueError as error:
        assert "unsafe" in str(error)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")
