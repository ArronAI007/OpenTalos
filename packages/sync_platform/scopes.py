"""What a backup contains and how it is restored (015 T057 support).

Scopes: settings, providers, agents, library. Paths inside the bundle are
relative; restore only writes to derived, whitelisted locations.
"""

from __future__ import annotations

import json
from pathlib import Path

from agent_platform.store import AgentPlatformStore
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore, ControlPlaneValidationError

AGENT_PREFIX = "agents/"
LIBRARY_PREFIX = "library/"


def selected_scopes(settings: dict) -> set[str]:
    return {
        part.strip()
        for part in str(settings.get("backup_scopes") or "").split(",")
        if part.strip()
    }


def collect_backup(control: ControlPlaneStore, data_dir: Path) -> dict[str, bytes]:
    settings = AppSettingsStore(control).get()
    scopes = selected_scopes(settings)
    files: dict[str, bytes] = {}
    if "settings" in scopes:
        files["settings.json"] = json.dumps(settings, ensure_ascii=False).encode()
    if "providers" in scopes:
        files["providers.json"] = json.dumps(control.export_accounts(), ensure_ascii=False).encode()
    if "agents" in scopes:
        for item in AgentPlatformStore(control.path).list_installations(installed_only=True):
            path = item.get("config_path")
            if not path:
                continue
            source = Path(path).expanduser()
            if source.is_file():
                files[f"{AGENT_PREFIX}{item['agent_id']}.json"] = source.read_bytes()
    if "library" in scopes:
        root = Path(data_dir) / "plugins"
        if root.is_dir():
            for path in root.rglob("*"):
                if path.is_file():
                    files[f"{LIBRARY_PREFIX}{path.relative_to(root).as_posix()}"] = path.read_bytes()
    return files


def apply_backup(control: ControlPlaneStore, data_dir: Path, files: dict[str, bytes]) -> list[str]:
    applied: list[str] = []
    settings_store = AppSettingsStore(control)
    if "settings.json" in files:
        try:
            settings_store.replace(json.loads(files["settings.json"]))
            applied.append("settings")
        except (json.JSONDecodeError, ControlPlaneValidationError) as error:
            raise ValueError(f"settings backup is invalid: {error}") from error
    if "providers.json" in files:
        existing = {account["name"] for account in control.list_accounts()}
        for account in json.loads(files["providers.json"]):
            if account.get("name") in existing:
                continue
            try:
                control.create_account(
                    provider=account["provider"], name=account["name"],
                    backend=account["backend"], api_key=account["api_key"],
                    base_url=account.get("base_url"), proxy_url=account.get("proxy_url"),
                )
            except (KeyError, ControlPlaneValidationError):
                continue
        applied.append("providers")
    if any(name.startswith(AGENT_PREFIX) for name in files):
        installations = {
            item["agent_id"]: item
            for item in AgentPlatformStore(control.path).list_installations(installed_only=True)
        }
        for name, data in files.items():
            if not name.startswith(AGENT_PREFIX):
                continue
            agent_id = name[len(AGENT_PREFIX):].rsplit(".", 1)[0]
            target = installations.get(agent_id, {}).get("config_path")
            if not target:
                continue
            path = Path(target).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        applied.append("agents")
    if any(name.startswith(LIBRARY_PREFIX) for name in files):
        root = Path(data_dir) / "plugins"
        for name, data in files.items():
            if not name.startswith(LIBRARY_PREFIX):
                continue
            relative = name[len(LIBRARY_PREFIX):]
            if ".." in Path(relative).parts:
                raise ValueError("unsafe library path in backup")
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        applied.append("library")
    return applied


def save_pre_restore(data_dir: Path, files: dict[str, bytes]) -> Path:
    """Write a local, unencrypted copy before applying a remote restore."""
    import base64
    import datetime
    import json
    import zstandard

    directory = Path(data_dir) / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
    target = directory / f"pre-restore-{stamp}.json.zst"
    payload = {"files": {name: base64.b64encode(data).decode() for name, data in files.items()}}
    target.write_bytes(zstandard.ZstdCompressor().compress(json.dumps(payload).encode()))
    return target
