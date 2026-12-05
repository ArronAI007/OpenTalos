from pathlib import Path

import pytest

from agent_runtime.capabilities import (
    CapabilityStore,
    CapabilityValidationError,
    capability_for_tool,
)
from agent_runtime.sessions import SessionStore


def test_manifest_and_default_policy(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "runtime.db")
    capabilities = CapabilityStore(store.path)
    session = store.create_session("task-1")
    manifest = {item["id"]: item for item in capabilities.manifest()}
    assert set(manifest) >= {"shell", "file_read", "web", "mcp", "subagent"}
    assert capability_for_tool("bash") == "shell"
    assert capability_for_tool("read") == "file_read"
    policy = {item["id"]: item for item in capabilities.policy(session["id"])}
    assert policy["shell"]["enabled"] is True
    assert policy["shell"]["source"] == "default"


def test_policy_update_and_disable(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "runtime.db")
    capabilities = CapabilityStore(store.path)
    session = store.create_session("task-1")
    updated = capabilities.update(
        session["id"],
        [{"id": "shell", "enabled": False, "approval": "always", "sandbox": "required"}],
    )
    shell = next(item for item in updated if item["id"] == "shell")
    assert shell["enabled"] is False
    assert shell["approval"] == "always"
    assert shell["source"] == "user"
    assert capabilities.decide(session["id"], "shell")["enabled"] is False
    with pytest.raises(CapabilityValidationError):
        capabilities.update(session["id"], [{"id": "unknown", "enabled": True}])
