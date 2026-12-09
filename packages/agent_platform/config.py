"""Atomic, locked, verified Agent configuration transactions."""

from __future__ import annotations

import base64
import contextlib
import copy
import difflib
import json
import os
import re
import tempfile
import time
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from .catalog import AgentDefinition
from .store import AgentPlatformStore


class AgentConfigError(RuntimeError):
    """Raised when an Agent configuration cannot be rendered or committed safely."""


class AgentConfigManager:
    def __init__(
        self,
        store: AgentPlatformStore,
        *,
        gateway_url: str,
        replace: Callable[[str | bytes | os.PathLike[str], str | bytes | os.PathLike[str]], None]
        = os.replace,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.store = store
        self.gateway_url = gateway_url.rstrip("/")
        self._replace = replace
        self._sleep = sleep

    def preview(
        self,
        definition: AgentDefinition,
        *,
        model: str,
        path: Path | None = None,
    ) -> dict[str, Any]:
        target = self._target_path(definition, path)
        before = target.read_text(encoding="utf-8") if target.exists() else ""
        after = _render_config(
            definition.config_format,
            before,
            model=model.strip(),
            gateway_url=self.gateway_url,
        )
        diff = list(
            difflib.unified_diff(
                before.splitlines(),
                after.splitlines(),
                fromfile=str(target),
                tofile=str(target),
                lineterm="",
            )
        )
        return {
            "agent_id": definition.id,
            "path": str(target),
            "existed": target.exists(),
            "changed": before != after,
            "before": before,
            "after": after,
            "diff": "\n".join(diff),
        }

    def apply(
        self,
        definition: AgentDefinition,
        *,
        model: str,
        path: Path | None = None,
    ) -> dict[str, Any]:
        if not definition.supports_configuration:
            raise AgentConfigError(
                f"{definition.name} has no safe automatic configuration adapter"
            )
        if not model.strip():
            raise AgentConfigError("a model binding is required")
        target = self._target_path(definition, path)
        with self._lock(target):
            before = target.read_bytes() if target.exists() else None
            mode = target.stat().st_mode if target.exists() else None
            before_text = before.decode("utf-8") if before is not None else ""
            after_text = _render_config(
                definition.config_format,
                before_text,
                model=model.strip(),
                gateway_url=self.gateway_url,
            )
            after = after_text.encode("utf-8")
            self.store.capture_snapshot(definition.id, target)
            self.store.record_backup(definition.id, target, before=before, mode=mode)
            try:
                _atomic_write(target, after, mode=mode, replace=self._replace)
                _verify(definition.config_format, target, after)
            except Exception as error:
                with contextlib.suppress(Exception):
                    _restore_bytes(target, before, mode=mode, replace=self._replace)
                self.store.add_transaction(
                    definition.id,
                    action="configure",
                    path=target,
                    before=before,
                    after=after,
                    status="failed",
                    message=str(error),
                )
                raise AgentConfigError(str(error)) from error
            transaction = self.store.add_transaction(
                definition.id,
                action="configure",
                path=target,
                before=before,
                after=after,
                status="ok",
            )
        return {
            "status": "ok",
            "agent_id": definition.id,
            "path": str(target),
            "transaction": transaction,
        }

    def restore(self, agent_id: str) -> dict[str, Any]:
        snapshots = self.store.list_snapshots(agent_id)
        if not snapshots:
            raise AgentConfigError("no managed configuration snapshot exists")
        restored: list[dict[str, Any]] = []
        for snapshot in snapshots:
            target = Path(snapshot["path"])
            with self._lock(target):
                before = target.read_bytes() if target.exists() else None
                mode = target.stat().st_mode if target.exists() else snapshot.get("mode")
                try:
                    _restore_bytes(
                        target,
                        snapshot["content"] if snapshot["existed"] else None,
                        mode=mode,
                        replace=self._replace,
                    )
                except Exception as error:
                    self.store.add_transaction(
                        agent_id,
                        action="restore",
                        path=target,
                        before=before,
                        after=snapshot["content"],
                        status="failed",
                        message=str(error),
                    )
                    raise AgentConfigError(str(error)) from error
                self.store.add_transaction(
                    agent_id,
                    action="restore",
                    path=target,
                    before=before,
                    after=snapshot["content"],
                    status="ok",
                )
                restored.append(
                    {
                        "path": str(target),
                        "restored": True,
                        "existed": snapshot["existed"],
                    }
                )
        return {"agent_id": agent_id, "restored": restored}

    def disconnect(
        self,
        definition: AgentDefinition,
        *,
        path: Path | None = None,
    ) -> dict[str, Any]:
        """Remove OpenTalos-managed model/provider settings, preserving the rest."""
        target = self._target_path(definition, path)
        with self._lock(target):
            if not target.exists():
                return {"status": "ok", "agent_id": definition.id, "path": str(target), "changed": False}
            before = target.read_bytes()
            mode = target.stat().st_mode
            before_text = before.decode("utf-8")
            after_text = _disconnect_config(
                definition.config_format,
                before_text,
                gateway_url=self.gateway_url,
            )
            if after_text == before_text:
                return {"status": "ok", "agent_id": definition.id, "path": str(target), "changed": False}
            after = after_text.encode("utf-8")
            self.store.record_backup(definition.id, target, before=before, mode=mode)
            try:
                _atomic_write(target, after, mode=mode, replace=self._replace)
                _verify(definition.config_format, target, after)
            except Exception as error:
                with contextlib.suppress(Exception):
                    _restore_bytes(target, before, mode=mode, replace=self._replace)
                self.store.add_transaction(
                    definition.id,
                    action="disconnect",
                    path=target,
                    before=before,
                    after=after,
                    status="failed",
                    message=str(error),
                )
                raise AgentConfigError(str(error)) from error
            transaction = self.store.add_transaction(
                definition.id,
                action="disconnect",
                path=target,
                before=before,
                after=after,
                status="ok",
            )
        return {
            "status": "ok",
            "agent_id": definition.id,
            "path": str(target),
            "changed": True,
            "transaction": transaction,
        }

    def _apply_skill_directory(
        self,
        definition: AgentDefinition,
        item: dict[str, Any],
        target: Path,
    ) -> dict[str, Any]:
        files = _library_files(item)
        skill_content = item.get("content")
        if isinstance(skill_content, str):
            files = [(relative, content) for relative, content in files if relative.as_posix() != "SKILL.md"]
            files.insert(0, (Path("SKILL.md"), skill_content.encode("utf-8")))
        if target.name != "SKILL.md":
            raise AgentConfigError("skill resource target must end in SKILL.md")
        skill_dir = target.parent
        for directory in _library_directories(item):
            (skill_dir / directory).mkdir(parents=True, exist_ok=True)
        written: list[tuple[Path, bytes | None, int | None]] = []
        main_after = b""
        with self._lock(target):
            try:
                for relative, content in files:
                    path = skill_dir / relative
                    before = path.read_bytes() if path.exists() else None
                    mode = path.stat().st_mode if path.exists() else None
                    self.store.capture_snapshot(definition.id, path)
                    self.store.record_backup(definition.id, path, before=before, mode=mode)
                    written.append((path, before, mode))
                    _atomic_write(path, content, mode=mode, replace=self._replace)
                    data = content
                    if relative.as_posix() == "SKILL.md":
                        main_after = data
                _verify("text", target, main_after)
            except Exception as error:
                for path, before, mode in reversed(written):
                    with contextlib.suppress(Exception):
                        _restore_bytes(path, before, mode=mode, replace=self._replace)
                raise AgentConfigError(f"could not write skill directory: {error}") from error
            self.store.record_library_binding(item["id"], definition.id, target)
            transaction = self.store.add_transaction(
                definition.id,
                action="library-skills",
                path=target,
                before=None,
                after=main_after or None,
                status="ok",
            )
        return {
            "status": "ok",
            "agent_id": definition.id,
            "item_id": item["id"],
            "path": str(target),
            "transaction": transaction,
        }

    def _remove_skill_directory(
        self,
        definition: AgentDefinition,
        item: dict[str, Any],
        target: Path,
    ) -> dict[str, Any]:
        files = _library_files(item)
        skill_dir = target.parent
        with self._lock(target):
            for relative, _ in reversed(files):
                path = skill_dir / relative
                if path.is_file():
                    self.store.record_backup(
                        definition.id,
                        path,
                        before=path.read_bytes(),
                        mode=path.stat().st_mode,
                    )
                    path.unlink()
            for directory in sorted(
                _library_directories(item), key=lambda path: len(path.parts), reverse=True
            ):
                with contextlib.suppress(OSError):
                    (skill_dir / directory).rmdir()
            self.store.remove_library_binding(item["id"], definition.id)
            self.store.add_transaction(
                definition.id,
                action="library-skills-remove",
                path=target,
                before=None,
                after=None,
                status="ok",
            )
        return {
            "status": "ok",
            "agent_id": definition.id,
            "item_id": item["id"],
            "path": str(target),
            "removed": True,
        }

    def restore_backup(
        self,
        definition: AgentDefinition,
        backup: dict[str, Any],
    ) -> dict[str, Any]:
        target = Path(str(backup["path"]))
        with self._lock(target):
            before = target.read_bytes() if target.exists() else None
            mode = target.stat().st_mode if target.exists() else backup.get("mode")
            content = backup.get("content") if backup.get("existed") else None
            try:
                _restore_bytes(
                    target,
                    content,
                    mode=mode,
                    replace=self._replace,
                )
            except Exception as error:
                self.store.add_transaction(
                    definition.id,
                    action="backup-restore",
                    path=target,
                    before=before,
                    after=content,
                    status="failed",
                    message=str(error),
                )
                raise AgentConfigError(str(error)) from error
            self.store.add_transaction(
                definition.id,
                action="backup-restore",
                path=target,
                before=before,
                after=content,
                status="ok",
            )
        return {"agent_id": definition.id, "path": str(target), "status": "ok"}

    def apply_library_item(
        self,
        definition: AgentDefinition,
        item: dict[str, Any],
    ) -> dict[str, Any]:
        if not definition.supports_configuration:
            raise AgentConfigError(
                f"{definition.name} has no safe automatic resource adapter"
            )
        target = self._resource_target(definition, item)
        if item.get("kind") == "skills" and _library_files(item):
            return self._apply_skill_directory(definition, item, target)
        with self._lock(target):
            before = target.read_bytes() if target.exists() else None
            mode = target.stat().st_mode if target.exists() else None
            before_text = before.decode("utf-8") if before is not None else ""
            after_text = _render_library_item(
                definition,
                item,
                before_text,
            )
            after = after_text.encode("utf-8")
            self.store.capture_snapshot(definition.id, target)
            self.store.record_backup(definition.id, target, before=before, mode=mode)
            try:
                _atomic_write(target, after, mode=mode, replace=self._replace)
                _verify(
                    definition.config_format
                    if item["kind"] == "mcp"
                    else "text",
                    target,
                    after,
                )
            except Exception as error:
                with contextlib.suppress(Exception):
                    _restore_bytes(target, before, mode=mode, replace=self._replace)
                self.store.add_transaction(
                    definition.id,
                    action=f"library-{item['kind']}",
                    path=target,
                    before=before,
                    after=after,
                    status="failed",
                    message=str(error),
                )
                raise AgentConfigError(str(error)) from error
            self.store.record_library_binding(item["id"], definition.id, target)
            transaction = self.store.add_transaction(
                definition.id,
                action=f"library-{item['kind']}",
                path=target,
                before=before,
                after=after,
                status="ok",
            )
        return {
            "status": "ok",
            "agent_id": definition.id,
            "item_id": item["id"],
            "path": str(target),
            "transaction": transaction,
        }

    def remove_library_item(
        self,
        definition: AgentDefinition,
        item_id: str,
    ) -> dict[str, Any]:
        item = self.store.get_library_item(item_id)
        if item is None:
            raise AgentConfigError("library item not found")
        binding = self.store.get_library_binding(item_id, definition.id)
        if binding is None:
            raise AgentConfigError("library item is not applied to this Agent")
        target = Path(binding["path"])
        if item.get("kind") == "skills" and _library_files(item):
            return self._remove_skill_directory(definition, item, target)
        with self._lock(target):
            before = target.read_bytes() if target.exists() else None
            mode = target.stat().st_mode if target.exists() else None
            if before is None:
                self.store.remove_library_binding(item_id, definition.id)
                return {
                    "status": "ok",
                    "agent_id": definition.id,
                    "item_id": item_id,
                    "path": str(target),
                    "removed": True,
                }
            before_text = before.decode("utf-8")
            after_text = _remove_library_item(definition, item, before_text)
            after = after_text.encode("utf-8") if after_text is not None else None
            self.store.record_backup(definition.id, target, before=before, mode=mode)
            try:
                if after is None:
                    target.unlink()
                else:
                    _atomic_write(target, after, mode=mode, replace=self._replace)
            except Exception as error:
                self.store.add_transaction(
                    definition.id,
                    action=f"library-{item['kind']}-remove",
                    path=target,
                    before=before,
                    after=after,
                    status="failed",
                    message=str(error),
                )
                raise AgentConfigError(str(error)) from error
            self.store.remove_library_binding(item_id, definition.id)
            self.store.add_transaction(
                definition.id,
                action=f"library-{item['kind']}-remove",
                path=target,
                before=before,
                after=after,
                status="ok",
            )
        return {
            "status": "ok",
            "agent_id": definition.id,
            "item_id": item_id,
            "path": str(target),
            "removed": True,
        }

    def _target_path(
        self,
        definition: AgentDefinition,
        explicit: Path | None,
    ) -> Path:
        if explicit is not None:
            return Path(explicit).expanduser()
        raw = definition.path_for_platform(_platform_name())
        if not raw:
            raise AgentConfigError(
                f"{definition.name} has no configuration path for this platform"
            )
        return Path(raw).expanduser()

    def _resource_target(
        self,
        definition: AgentDefinition,
        item: dict[str, Any],
    ) -> Path:
        kind = item["kind"]
        templates = definition.resource_paths
        template = templates.get(kind)
        if kind == "mcp" and not template:
            template = definition.path_for_platform(_platform_name())
        if not template:
            raise AgentConfigError(
                f"{definition.name} does not support the {kind} library"
            )
        if kind in {"skills", "hooks", "env", "subagents", "commands", "plugins"}:
            template = template.format(name=_safe_name(item["name"]))
        return Path(template).expanduser()

    @contextlib.contextmanager
    def _lock(self, target: Path, timeout: float = 5.0) -> Iterator[None]:
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_path = target.with_name(f".{target.name}.opentalos.lock")
        deadline = time.monotonic() + timeout
        descriptor: int | None = None
        while descriptor is None:
            try:
                descriptor = os.open(
                    lock_path,
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    0o600,
                )
            except FileExistsError:
                try:
                    stale = time.time() - lock_path.stat().st_mtime > 30
                except FileNotFoundError:
                    continue
                if stale:
                    with contextlib.suppress(FileNotFoundError):
                        lock_path.unlink()
                    continue
                if time.monotonic() >= deadline:
                    raise AgentConfigError(f"configuration is locked: {target}")
                self._sleep(0.05)
        try:
            os.write(descriptor, str(os.getpid()).encode("ascii"))
            os.close(descriptor)
            descriptor = None
            yield
        finally:
            if descriptor is not None:
                os.close(descriptor)
            with contextlib.suppress(FileNotFoundError):
                lock_path.unlink()


def _render_config(
    config_format: str,
    before: str,
    *,
    model: str,
    gateway_url: str,
) -> str:
    if not model:
        raise AgentConfigError("a model binding is required")
    if config_format == "codex-toml":
        return _render_codex_toml(before, model=model, gateway_url=gateway_url)
    if config_format == "pi-models-json":
        payload = _parse_json_object(before)
        providers = payload.setdefault("providers", {})
        if not isinstance(providers, dict):
            raise AgentConfigError("providers must be a JSON object")
        providers["opentalos"] = {
            "name": "OpenTalos Gateway",
            "baseUrl": gateway_url,
            "api": "openai-completions",
            "apiKey": "opentalos-local",
            "headers": {"X-OpenTalos-Client": "pi"},
            "models": [
                {
                    "id": model,
                    "name": f"OpenTalos · {model}",
                }
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if config_format in {
        "json-env",
        "claude-settings",
        "gemini-settings",
        "opencode-json",
    }:
        payload = _parse_json_object(before)
        if config_format in {"json-env", "claude-settings"}:
            env = payload.setdefault("env", {})
            if not isinstance(env, dict):
                raise AgentConfigError("env must be a JSON object")
            env.update(
                {
                    "ANTHROPIC_BASE_URL": gateway_url,
                    "ANTHROPIC_AUTH_TOKEN": "opentalos-local",
                    "ANTHROPIC_MODEL": model,
                    "OPENAI_BASE_URL": gateway_url,
                    "OPENAI_API_KEY": "opentalos-local",
                    "OPENAI_MODEL": model,
                }
            )
        elif config_format == "gemini-settings":
            payload["model"] = model
            env = payload.setdefault("env", {})
            if not isinstance(env, dict):
                raise AgentConfigError("env must be a JSON object")
            env.update(
                {
                    "OPENAI_BASE_URL": gateway_url,
                    "OPENAI_API_KEY": "opentalos-local",
                    "OPENAI_MODEL": model,
                }
            )
        else:
            providers = payload.setdefault("provider", {})
            if not isinstance(providers, dict):
                raise AgentConfigError("provider must be a JSON object")
            providers["opentalos"] = {
                "npm": "@ai-sdk/openai-compatible",
                "name": "OpenTalos Gateway",
                "options": {
                    "baseURL": gateway_url,
                    "apiKey": "opentalos-local",
                },
                "models": {model: {"name": model}},
            }
            payload["model"] = f"opentalos/{model}"
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    raise AgentConfigError(f"unsupported configuration format: {config_format}")


def _library_files(item: dict[str, Any]) -> list[tuple[Path, bytes]]:
    metadata = item.get("metadata") or {}
    raw_files = metadata.get("files") if isinstance(metadata, dict) else None
    if not isinstance(raw_files, list):
        return []
    files: list[tuple[Path, bytes]] = []
    for entry in raw_files:
        if not isinstance(entry, dict):
            continue
        raw_path = str(entry.get("path") or "").strip()
        content = entry.get("content")
        content_b64 = entry.get("content_b64")
        if not raw_path:
            continue
        relative = Path(raw_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise AgentConfigError(f"invalid skill file path: {raw_path}")
        if isinstance(content, str):
            files.append((relative, content.encode("utf-8")))
        elif isinstance(content_b64, str):
            try:
                files.append((relative, base64.b64decode(content_b64, validate=True)))
            except (ValueError, TypeError) as error:
                raise AgentConfigError(f"invalid base64 skill file: {raw_path}") from error
    return files


def _library_directories(item: dict[str, Any]) -> list[Path]:
    metadata = item.get("metadata") or {}
    raw_dirs = metadata.get("directories") if isinstance(metadata, dict) else None
    if not isinstance(raw_dirs, list):
        return []
    directories: list[Path] = []
    for raw in raw_dirs:
        if not isinstance(raw, str):
            continue
        relative = Path(raw)
        if relative.is_absolute() or ".." in relative.parts:
            raise AgentConfigError(f"invalid skill directory path: {raw}")
        directories.append(relative)
    return directories


def _render_library_item(
    definition: AgentDefinition,
    item: dict[str, Any],
    before: str,
) -> str:
    kind = item["kind"]
    if kind == "mcp":
        entry = _mcp_entry(item)
        if definition.config_format == "codex-toml":
            return _render_codex_mcp(before, item=item, entry=entry)
        if definition.config_format in {
            "json-env",
            "claude-settings",
            "gemini-settings",
            "opencode-json",
        }:
            payload = _parse_json_object(before)
            servers = payload.setdefault("mcpServers", {})
            if not isinstance(servers, dict):
                raise AgentConfigError("mcpServers must be a JSON object")
            servers[_mcp_key(item)] = entry
            return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        raise AgentConfigError(
            f"{definition.name} has no safe MCP resource format"
        )
    if kind == "instructions":
        return _upsert_markdown_block(before, item)
    if kind == "hooks":
        if definition.config_format == "pi-models-json":
            return _render_pi_hooks(before, item)
        if definition.config_format in {
            "codex-toml",
            "json-env",
            "claude-settings",
            "gemini-settings",
            "opencode-json",
        }:
            return _render_hooks_json(
                before,
                item,
                timeout_multiplier=1000 if definition.config_format == "gemini-settings" else 1,
            )
        raise AgentConfigError(f"{definition.name} has no safe hooks resource format")
    if kind == "env":
        if definition.config_format == "codex-toml":
            return _render_codex_env(before, item)
        if definition.config_format == "pi-models-json":
            return _render_pi_env(before, item)
        if definition.config_format in {
            "json-env",
            "claude-settings",
            "gemini-settings",
            "opencode-json",
        }:
            return _render_env_json(before, item)
        raise AgentConfigError(f"{definition.name} has no safe env resource format")
    if kind in {"skills", "subagents", "commands", "plugins"}:
        return str(item["content"])
    raise AgentConfigError(f"unsupported library kind: {kind}")


def _remove_library_item(
    definition: AgentDefinition,
    item: dict[str, Any],
    before: str,
) -> str | None:
    kind = item["kind"]
    if kind == "instructions":
        return _remove_markdown_block(before, item["id"])
    if kind == "mcp":
        if definition.config_format == "codex-toml":
            return _remove_managed_lines(before, item["id"])
        payload = _parse_json_object(before)
        servers = payload.get("mcpServers")
        if isinstance(servers, dict):
            servers.pop(_mcp_key(item), None)
            if not servers:
                payload.pop("mcpServers", None)
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if kind == "hooks":
        if definition.config_format == "pi-models-json":
            return _remove_pi_hooks(before, item)
        if definition.config_format in {
            "codex-toml",
            "json-env",
            "claude-settings",
            "gemini-settings",
            "opencode-json",
        }:
            return _remove_hooks_json(before, item)
        raise AgentConfigError(f"{definition.name} has no safe hooks resource format")
    if kind == "env":
        if definition.config_format == "codex-toml":
            return _remove_codex_env(before, item)
        if definition.config_format == "pi-models-json":
            return _remove_pi_env(before, item)
        if definition.config_format in {
            "json-env",
            "claude-settings",
            "gemini-settings",
            "opencode-json",
        }:
            return _remove_env_json(before, item)
        raise AgentConfigError(f"{definition.name} has no safe env resource format")
    if kind in {"skills", "subagents", "commands", "plugins"}:
        return None
    raise AgentConfigError(f"unsupported library kind: {kind}")


_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _env_entries(content: str) -> dict[str, str]:
    entries: dict[str, str] = {}
    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise AgentConfigError(f"invalid environment variable line: {raw!r}")
        name, value = line.split("=", 1)
        name = name.strip()
        if not _ENV_NAME.fullmatch(name):
            raise AgentConfigError(f"invalid environment variable name: {name!r}")
        entries[name] = value.strip()
    if not entries:
        raise AgentConfigError("environment resource has no KEY=VALUE entries")
    return entries


def _hook_entries(content: str) -> list[dict[str, Any]]:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as error:
        raise AgentConfigError(f"hooks resource must be a JSON object or array: {error}") from error
    entries = payload if isinstance(payload, list) else [payload]
    hooks: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise AgentConfigError("each hook must be a JSON object")
        event = entry.get("event")
        command = entry.get("command")
        if not isinstance(event, str) or not event.strip():
            raise AgentConfigError("hook.event is required")
        if not isinstance(command, str) or not command.strip():
            raise AgentConfigError("hook.command is required")
        matcher = entry.get("matcher")
        if matcher is not None and not isinstance(matcher, str):
            raise AgentConfigError("hook.matcher must be a string")
        timeout = entry.get("timeout")
        if timeout is not None and (not isinstance(timeout, int) or timeout < 1):
            raise AgentConfigError("hook.timeout must be a positive integer")
        hooks.append(
            {
                "event": event.strip(),
                "command": command,
                "matcher": matcher or None,
                "timeout": timeout,
            }
        )
    if not hooks:
        raise AgentConfigError("hooks resource has no hook entries")
    return hooks


def _render_env_json(before: str, item: dict[str, Any]) -> str:
    payload = _parse_json_object(before)
    env = payload.setdefault("env", {})
    if not isinstance(env, dict):
        raise AgentConfigError("env must be a JSON object")
    env.update(_env_entries(str(item["content"])))
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _remove_env_json(before: str, item: dict[str, Any]) -> str:
    payload = _parse_json_object(before)
    env = payload.get("env")
    if isinstance(env, dict):
        for name in _env_entries(str(item["content"])):
            env.pop(name, None)
        if not env:
            payload.pop("env", None)
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _render_codex_env(before: str, item: dict[str, Any]) -> str:
    entries = _env_entries(str(item["content"]))
    cleaned = _remove_managed_lines(before, item["id"]).rstrip()
    lines = cleaned.splitlines()
    header = "[shell_environment_policy.set]"
    block = [
        f"# BEGIN OPENTALOS {item['id']}",
        *[f"{name} = {_toml_string(value)}" for name, value in entries.items()],
        f"# END OPENTALOS {item['id']}",
    ]
    try:
        header_at = next(
            index for index, line in enumerate(lines) if line.strip() == header
        )
    except StopIteration:
        lines.extend(["", header, *block])
    else:
        lines[header_at + 1 : header_at + 1] = block
    rendered = "\n".join(lines).strip() + "\n"
    try:
        tomllib.loads(rendered)
    except tomllib.TOMLDecodeError as error:
        raise AgentConfigError(f"invalid Codex TOML after env update: {error}") from error
    return rendered


def _remove_codex_env(before: str, item: dict[str, Any]) -> str:
    cleaned = _remove_managed_lines(before, item["id"]).rstrip()
    rendered = cleaned + "\n" if cleaned else ""
    try:
        tomllib.loads(rendered)
    except tomllib.TOMLDecodeError as error:
        raise AgentConfigError(f"invalid Codex TOML after env removal: {error}") from error
    return rendered


_PI_ENV_MARK = "// OPENTALOS: written by OpenTalos"
_PI_ENV_LINE = "const OPENTALOS_ENV = "


_PI_HOOKS_MARK = "// OPENTALOS: hooks written by OpenTalos"
_PI_HOOKS_LINE = "const OPENTALOS_HOOKS = "
_PI_HOOK_EVENTS = {
    "SessionStart": "session_start",
    "UserPromptSubmit": "input",
    "PreToolUse": "tool_call",
    "PostToolUse": "tool_result",
    "Stop": "turn_end",
}


def _render_pi_hooks(before: str, item: dict[str, Any]) -> str:
    current = _read_pi_hooks(before)
    for entry in _hook_entries(str(item["content"])):
        event = _PI_HOOK_EVENTS.get(entry["event"], entry["event"])
        current = [
            item
            for item in current
            if not (item["event"] == event and item["command"] == entry["command"])
        ]
        current.append({"event": event, "command": entry["command"]})
    return _write_pi_hooks(current)


def _remove_pi_hooks(before: str, item: dict[str, Any]) -> str | None:
    current = _read_pi_hooks(before)
    for entry in _hook_entries(str(item["content"])):
        event = _PI_HOOK_EVENTS.get(entry["event"], entry["event"])
        current = [
            existing
            for existing in current
            if not (existing["event"] == event and existing["command"] == entry["command"])
        ]
    return _write_pi_hooks(current) if current else None


def _read_pi_hooks(before: str) -> list[dict[str, str]]:
    if not before.strip():
        return []
    if not before.startswith(_PI_HOOKS_MARK):
        raise AgentConfigError(
            "Pi hooks extension is user-owned; remove it before using OpenTalos hooks"
        )
    for line in before.splitlines():
        stripped = line.strip()
        if not stripped.startswith(_PI_HOOKS_LINE):
            continue
        raw = stripped[len(_PI_HOOKS_LINE) :].rstrip(";").strip()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise AgentConfigError(f"cannot read Pi hooks extension: {error}") from error
        if not isinstance(payload, list):
            raise AgentConfigError("Pi hooks extension has an invalid hook list")
        return [
            {"event": str(item["event"]), "command": str(item["command"])}
            for item in payload
            if isinstance(item, dict) and item.get("event") and item.get("command")
        ]
    raise AgentConfigError("Pi hooks extension has no OpenTalos hook list")


def _write_pi_hooks(hooks: list[dict[str, str]]) -> str:
    payload = json.dumps(hooks, ensure_ascii=False, separators=(",", ":"))
    return (
        f"{_PI_HOOKS_MARK}\n"
        f"{_PI_HOOKS_LINE}{payload};\n"
        "export default function (pi) {\n"
        "\tfor (const hook of OPENTALOS_HOOKS) {\n"
        "\t\tpi.on(hook.event, async (_event, ctx) => {\n"
        '\t\t\tawait pi.exec("sh", ["-c", hook.command], { signal: ctx.signal });\n'
        "\t\t});\n"
        "\t}\n"
        "}\n"
    )


def _render_pi_env(before: str, item: dict[str, Any]) -> str:
    entries = _env_entries(str(item["content"]))
    current = _read_pi_env(before)
    current.update(entries)
    return _write_pi_env(current)


def _remove_pi_env(before: str, item: dict[str, Any]) -> str | None:
    current = _read_pi_env(before)
    for name in _env_entries(str(item["content"])):
        current.pop(name, None)
    return _write_pi_env(current) if current else None


def _read_pi_env(before: str) -> dict[str, str]:
    if not before.strip():
        return {}
    if not before.startswith(_PI_ENV_MARK):
        raise AgentConfigError(
            "Pi environment extension is user-owned; remove it before using OpenTalos env resources"
        )
    for line in before.splitlines():
        stripped = line.strip()
        if not stripped.startswith(_PI_ENV_LINE):
            continue
        raw = stripped[len(_PI_ENV_LINE) :].rstrip(";").strip()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise AgentConfigError(f"cannot read Pi environment extension: {error}") from error
        if not isinstance(payload, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in payload.items()
        ):
            raise AgentConfigError("Pi environment extension has an invalid variable map")
        return dict(payload)
    raise AgentConfigError("Pi environment extension has no OpenTalos variable map")


def _write_pi_env(entries: dict[str, str]) -> str:
    payload = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return (
        f"{_PI_ENV_MARK}\n"
        f"{_PI_ENV_LINE}{payload};\n"
        "export default function () {\n"
        "\tfor (const [name, value] of Object.entries(OPENTALOS_ENV)) {\n"
        "\t\tif (process.env[name] === undefined) process.env[name] = value;\n"
        "\t}\n"
        "}\n"
    )


def _render_hooks_json(
    before: str,
    item: dict[str, Any],
    *,
    timeout_multiplier: int = 1,
) -> str:
    payload = _parse_json_object(before)
    hooks = payload.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise AgentConfigError("hooks must be a JSON object")
    for entry in _hook_entries(str(item["content"])):
        event_hooks = hooks.setdefault(entry["event"], [])
        if not isinstance(event_hooks, list):
            raise AgentConfigError(f"hooks.{entry['event']} must be an array")
        _drop_hook(event_hooks, entry)
        group: dict[str, Any] = {
            "hooks": [
                {
                    "type": "command",
                    "command": entry["command"],
                    **(
                        {"timeout": entry["timeout"] * timeout_multiplier}
                        if entry["timeout"]
                        else {}
                    ),
                }
            ]
        }
        if entry["matcher"]:
            group["matcher"] = entry["matcher"]
        event_hooks.append(group)
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _remove_hooks_json(before: str, item: dict[str, Any]) -> str:
    payload = _parse_json_object(before)
    hooks = payload.get("hooks")
    if isinstance(hooks, dict):
        for entry in _hook_entries(str(item["content"])):
            event_hooks = hooks.get(entry["event"])
            if isinstance(event_hooks, list):
                _drop_hook(event_hooks, entry)
                if not event_hooks:
                    hooks.pop(entry["event"], None)
        if not hooks:
            payload.pop("hooks", None)
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _drop_hook(event_hooks: list[Any], entry: dict[str, Any]) -> None:
    for group in list(event_hooks):
        if not isinstance(group, dict):
            continue
        if entry["matcher"] and group.get("matcher") != entry["matcher"]:
            continue
        inner = group.get("hooks")
        if not isinstance(inner, list):
            continue
        filtered = [
            hook
            for hook in inner
            if not (isinstance(hook, dict) and hook.get("command") == entry["command"])
        ]
        if len(filtered) != len(inner):
            group["hooks"] = filtered
        if not filtered:
            event_hooks.remove(group)


def _upsert_markdown_block(before: str, item: dict[str, Any]) -> str:
    cleaned = _remove_markdown_block(before, item["id"]).rstrip()
    begin = f"<!-- BEGIN OPENTALOS {item['id']} -->"
    end = f"<!-- END OPENTALOS {item['id']} -->"
    block = f"{begin}\n{str(item['content']).rstrip()}\n{end}"
    return f"{cleaned}\n\n{block}\n" if cleaned else f"{block}\n"


def _remove_markdown_block(before: str, item_id: str) -> str:
    begin = re.escape(f"<!-- BEGIN OPENTALOS {item_id} -->")
    end = re.escape(f"<!-- END OPENTALOS {item_id} -->")
    cleaned = re.sub(
        rf"\n*{begin}.*?{end}\n*",
        "\n",
        before,
        flags=re.DOTALL,
    )
    return cleaned.strip() + "\n" if cleaned.strip() else ""


def _render_codex_mcp(
    before: str,
    *,
    item: dict[str, Any],
    entry: dict[str, Any],
) -> str:
    cleaned = _remove_managed_lines(before, item["id"]).rstrip()
    name = _mcp_key(item)
    lines = [
        f"# BEGIN OPENTALOS {item['id']}",
        f"[mcp_servers.{json.dumps(name)}]",
    ]
    if entry.get("command"):
        lines.append(f"command = {_toml_string(str(entry['command']))}")
    if entry.get("args"):
        args = ", ".join(_toml_string(str(value)) for value in entry["args"])
        lines.append(f"args = [{args}]")
    if entry.get("url"):
        lines.append(f"url = {_toml_string(str(entry['url']))}")
    if entry.get("env"):
        values = ", ".join(
            f"{key} = {_toml_string(str(value))}"
            for key, value in entry["env"].items()
        )
        lines.append(f"env = {{ {values} }}")
    lines.append(f"# END OPENTALOS {item['id']}")
    rendered = f"{cleaned}\n\n{'\n'.join(lines)}\n" if cleaned else f"{'\n'.join(lines)}\n"
    try:
        tomllib.loads(rendered)
    except tomllib.TOMLDecodeError as error:
        raise AgentConfigError(f"invalid MCP TOML after update: {error}") from error
    return rendered


def _remove_managed_lines(before: str, item_id: str) -> str:
    begin = re.escape(f"# BEGIN OPENTALOS {item_id}")
    end = re.escape(f"# END OPENTALOS {item_id}")
    cleaned = re.sub(
        rf"\n*{begin}.*?{end}\n*",
        "\n",
        before,
        flags=re.DOTALL,
    )
    return cleaned.strip() + "\n" if cleaned.strip() else ""


def _mcp_entry(item: dict[str, Any]) -> dict[str, Any]:
    metadata = item.get("metadata") or {}
    if metadata:
        return dict(metadata)
    try:
        entry = json.loads(item.get("content") or "{}")
    except json.JSONDecodeError as error:
        raise AgentConfigError(f"MCP content must be a JSON object: {error}") from error
    if not isinstance(entry, dict) or not entry:
        raise AgentConfigError("MCP metadata or JSON content is required")
    return entry


def _mcp_key(item: dict[str, Any]) -> str:
    return f"opentalos-{_safe_name(item['name'])}-{str(item['id'])[:8]}"


def _safe_name(value: str) -> str:
    name = re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-.")
    return name or "item"


def _render_codex_toml(before: str, *, model: str, gateway_url: str) -> str:
    managed_start = "# BEGIN OPENTALOS MANAGED"
    managed_end = "# END OPENTALOS MANAGED"
    lines = before.splitlines()
    if managed_start in lines and managed_end in lines:
        start = lines.index(managed_start)
        end = lines.index(managed_end)
        lines = lines[:start] + lines[end + 1 :]

    top_level_end = next(
        (index for index, line in enumerate(lines) if line.lstrip().startswith("[")),
        len(lines),
    )
    top = lines[:top_level_end]
    rest = lines[top_level_end:]
    replacements = {
        "model": f'model = {_toml_string(model)}',
        "model_provider": 'model_provider = "opentalos"',
    }
    found: set[str] = set()
    next_top: list[str] = []
    for line in top:
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key in replacements:
            if key not in found:
                next_top.append(replacements[key])
                found.add(key)
            continue
        next_top.append(line)
    missing = [replacements[key] for key in ("model_provider", "model") if key not in found]
    if missing:
        insertion = 0
        while insertion < len(next_top) and (
            not next_top[insertion].strip() or next_top[insertion].lstrip().startswith("#")
        ):
            insertion += 1
        next_top[insertion:insertion] = missing
    while next_top and not next_top[-1].strip():
        next_top.pop()

    managed = [
        managed_start,
        "[model_providers.opentalos]",
        'name = "OpenTalos Gateway"',
        f"base_url = {_toml_string(gateway_url)}",
        'wire_api = "responses"',
        'http_headers = { Authorization = "Bearer opentalos-local", X-OpenTalos-Client = "codex" }',
        managed_end,
    ]
    rendered = "\n".join([*next_top, "", *rest, "", *managed]).strip() + "\n"
    try:
        tomllib.loads(rendered)
    except tomllib.TOMLDecodeError as error:
        raise AgentConfigError(f"invalid Codex TOML after update: {error}") from error
    return rendered


def _disconnect_config(config_format: str, before: str, *, gateway_url: str) -> str:
    if config_format == "codex-toml":
        return _disconnect_codex_toml(before)
    payload = _parse_json_object(before)
    changed = False
    providers = payload.get("providers")
    if isinstance(providers, dict) and providers.pop("opentalos", None) is not None:
        changed = True
    provider = payload.get("provider")
    if isinstance(provider, dict) and provider.pop("opentalos", None) is not None:
        changed = True
    env = payload.get("env")
    if isinstance(env, dict):
        for key in (
            "ANTHROPIC_BASE_URL",
            "ANTHROPIC_AUTH_TOKEN",
            "ANTHROPIC_MODEL",
            "OPENAI_BASE_URL",
            "OPENAI_API_KEY",
            "OPENAI_MODEL",
        ):
            if env.get(key) in {gateway_url, "opentalos-local"}:
                env.pop(key, None)
                changed = True
        if not env:
            payload.pop("env", None)
    model = payload.get("model")
    if isinstance(model, str) and model.startswith("opentalos/"):
        payload.pop("model", None)
        changed = True
    if not changed:
        return before
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _disconnect_codex_toml(before: str) -> str:
    managed_start = "# BEGIN OPENTALOS MANAGED"
    managed_end = "# END OPENTALOS MANAGED"
    lines = before.splitlines()
    if managed_start in lines and managed_end in lines:
        start = lines.index(managed_start)
        end = lines.index(managed_end)
        lines = lines[:start] + lines[end + 1 :]

    output: list[str] = []
    skipping_provider = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            table = stripped.strip("[]").strip()
            skipping_provider = table == "model_providers.opentalos" or table.startswith(
                "model_providers.opentalos."
            )
            if skipping_provider:
                continue
        if not skipping_provider:
            output.append(line)

    top_end = next(
        (index for index, line in enumerate(output) if line.lstrip().startswith("[")),
        len(output),
    )
    top = output[:top_end]
    rest = output[top_end:]
    provider_is_opentalos = any(
        _toml_top_value(line, "model_provider") == "opentalos" for line in top
    )
    kept_top: list[str] = []
    for line in top:
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key == "model_provider" and _toml_top_value(line, "model_provider") == "opentalos":
            continue
        if key == "model" and provider_is_opentalos:
            continue
        kept_top.append(line)
    while kept_top and not kept_top[-1].strip():
        kept_top.pop()
    while rest and not rest[0].strip():
        rest.pop(0)
    rendered = "\n".join([*kept_top, *([""] if kept_top and rest else []), *rest]).strip()
    if not rendered:
        return ""
    rendered += "\n"
    try:
        tomllib.loads(rendered)
    except tomllib.TOMLDecodeError as error:
        raise AgentConfigError(f"invalid Codex TOML after disconnect: {error}") from error
    return rendered


def _toml_top_value(line: str, key: str) -> str | None:
    if "=" not in line:
        return None
    name, value = line.split("=", 1)
    if name.strip() != key:
        return None
    return value.split("#", 1)[0].strip().strip('"').strip("'")


def _parse_json_object(before: str) -> dict[str, Any]:
    if not before.strip():
        return {}
    try:
        payload = json.loads(before)
    except json.JSONDecodeError as error:
        raise AgentConfigError(f"invalid JSON configuration: {error}") from error
    if not isinstance(payload, dict):
        raise AgentConfigError("Agent JSON configuration must be an object")
    return copy.deepcopy(payload)


def _atomic_write(
    target: Path,
    content: bytes,
    *,
    mode: int | None,
    replace: Callable[[str | bytes | os.PathLike[str], str | bytes | os.PathLike[str]], None],
) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".opentalos.tmp",
        dir=target.parent,
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(temporary, mode)
        replace(temporary, target)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)


def _restore_bytes(
    target: Path,
    content: bytes | None,
    *,
    mode: int | None,
    replace: Callable[[str | bytes | os.PathLike[str], str | bytes | os.PathLike[str]], None],
) -> None:
    if content is None:
        with contextlib.suppress(FileNotFoundError):
            target.unlink()
        return
    _atomic_write(target, content, mode=mode, replace=replace)


def _verify(config_format: str, target: Path, expected: bytes) -> None:
    actual = target.read_bytes()
    if actual != expected:
        raise AgentConfigError("configuration verification failed: bytes differ")
    if config_format == "codex-toml":
        try:
            tomllib.loads(actual.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            raise AgentConfigError(f"configuration verification failed: {error}") from error
    elif config_format.endswith("-json") or config_format.endswith("-settings"):
        try:
            json.loads(actual.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AgentConfigError(f"configuration verification failed: {error}") from error


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _platform_name() -> str:
    import sys

    return sys.platform
