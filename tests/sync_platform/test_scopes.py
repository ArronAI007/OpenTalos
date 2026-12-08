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


def test_agents_and_library_scopes(tmp_path: Path) -> None:
    from agent_platform.store import AgentPlatformStore

    control = ControlPlaneStore(tmp_path / "chat.db")
    AppSettingsStore(control).update({"backup_scopes": "agents,library"})
    config = tmp_path / "agent.json"
    config.write_text('{"mcp":1}')
    store = AgentPlatformStore(control.path)
    store.save_installations([{
        "agent_id": "demo", "name": "Demo", "installed": True, "version": "1",
        "install_path": str(tmp_path / "demo"), "install_source": "test",
        "config_path": str(config), "platform": "darwin", "compatibility": "compatible",
        "compatibility_path": None, "install_hint": None,
    }])
    plugins = tmp_path / "data" / "plugins" / "demo"
    plugins.mkdir(parents=True)
    (plugins / "index.js").write_text("console.log(1)")

    files = collect_backup(control, tmp_path / "data")
    assert files["agents/demo.json"] == b'{"mcp":1}'
    assert files["library/demo/index.js"] == b"console.log(1)"

    config.write_text("{}")
    (plugins / "index.js").unlink()
    applied = apply_backup(control, tmp_path / "data", files)
    assert applied == ["agents", "library"]
    assert config.read_text() == '{"mcp":1}'
    assert (plugins / "index.js").read_text() == "console.log(1)"
