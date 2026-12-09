from pathlib import Path

import httpx
import pytest

from agent_platform.catalog import AgentDefinition
from agent_platform.service import AgentPlatformService
from agent_platform.store import AgentPlatformStore
from db import ChatStore
from main import create_app
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor
from runtime import ChatRuntime


def _definition(tmp_path: Path) -> AgentDefinition:
    return AgentDefinition(
        id="codex",
        name="Codex",
        commands=("codex",),
        config_paths={"darwin": (str(tmp_path / "codex.toml"),)},
        config_format="codex-toml",
        compatibility="native",
        compatibility_path="Native Codex TOML adapter",
        install_hint="npm install -g @openai/codex",
        update_plan={"npm": ("npm", "install", "-g", "@openai/codex@latest")},
        resource_paths={"instructions": str(tmp_path / "AGENTS.md")},
        catalog_source="test",
    )


@pytest.fixture
async def agent_platform_api(tmp_path: Path, scripted_client):
    db_path = tmp_path / "chat.db"
    runtime = ChatRuntime(
        ChatStore(db_path),
        model_client=scripted_client(),
        trace_dir=tmp_path / "traces",
    )
    control_store = ControlPlaneStore(db_path)
    account = control_store.create_account(
        provider="openai",
        name="Work",
        backend="openai-compatible",
        api_key="secret",
    )
    control_store.replace_models(
        account["id"],
        [
            ModelDescriptor(
                model_id="gpt-5",
                display_name="GPT-5",
                protocol="openai-chat",
                context_window=200000,
                supports_tools=True,
                supports_thinking=True,
                source="provider",
            )
        ],
    )
    platform_store = AgentPlatformStore(db_path)
    service = AgentPlatformService(
        platform_store,
        control_store,
        catalog=[_definition(tmp_path)],
        gateway_url="http://127.0.0.1:3421/v1",
    )
    service.discovery = type(
        "Discovery",
        (),
        {
            "discover": lambda self, agent_id=None: [
                {
                    "agent_id": "codex",
                    "name": "Codex",
                    "installed": True,
                    "version": "1.2.3",
                    "install_path": "/usr/local/bin/codex",
                    "install_source": "command",
                    "config_path": str(tmp_path / "codex.toml"),
                    "platform": "darwin",
                    "compatibility": "native",
                    "compatibility_path": "Native Codex TOML adapter",
                }
            ]
        },
    )()
    app = create_app(
        runtime,
        eval_cases_path=tmp_path / "eval_cases.json",
        model_control_store=control_store,
        agent_platform_service=service,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield client


async def test_agent_platform_catalog_discovery_and_model_picker(
    agent_platform_api,
) -> None:
    catalog = await agent_platform_api.get("/api/agent-platform/catalog")
    assert catalog.status_code == 200
    assert catalog.json()["agents"][0]["id"] == "codex"

    discovered = await agent_platform_api.post("/api/agent-platform/discover")
    assert discovered.json()["agents"][0]["version"] == "1.2.3"

    resources = await agent_platform_api.get("/api/agent-platform/resources")
    assert resources.status_code == 200
    assert resources.json()["agents"][0]["id"] == "codex"

    models = await agent_platform_api.get(
        "/api/agent-platform/agents/codex/models"
    )
    assert models.status_code == 200
    option = models.json()["models"][0]
    assert option["value"] == "openai/Work/gpt-5"
    assert option["eligible"] is True


async def test_agent_platform_binding_configure_preview_and_restore(
    agent_platform_api,
    tmp_path: Path,
) -> None:
    binding = await agent_platform_api.patch(
        "/api/agent-platform/agents/codex/binding",
        json={
            "model": "openai/Work/gpt-5",
            "shortlist": ["openai/Work/gpt-5"],
            "routing_preference": "openai/Work/gpt-5",
        },
    )
    assert binding.status_code == 200

    preview = await agent_platform_api.post(
        "/api/agent-platform/agents/codex/configuration/preview"
    )
    assert preview.status_code == 200
    assert preview.json()["changed"] is True

    applied = await agent_platform_api.post(
        "/api/agent-platform/agents/codex/configuration/apply"
    )
    assert applied.status_code == 200
    assert (tmp_path / "codex.toml").exists()

    restored = await agent_platform_api.post(
        "/api/agent-platform/agents/codex/restore"
    )
    assert restored.status_code == 200
    assert (tmp_path / "codex.toml").exists() is False


async def test_agent_platform_binding_can_be_cleared(agent_platform_api, tmp_path: Path) -> None:
    created = await agent_platform_api.patch(
        "/api/agent-platform/agents/codex/binding",
        json={"model": "openai/Work/gpt-5", "shortlist": ["openai/Work/gpt-5"]},
    )
    assert created.status_code == 200
    applied = await agent_platform_api.post(
        "/api/agent-platform/agents/codex/configuration/apply"
    )
    assert applied.status_code == 200
    config = (tmp_path / "codex.toml").read_text()
    assert "model_provider = \"opentalos\"" in config
    assert "[model_providers.opentalos]" in config

    cleared = await agent_platform_api.delete(
        "/api/agent-platform/agents/codex/binding"
    )
    assert cleared.status_code == 204
    config = (tmp_path / "codex.toml").read_text()
    assert "opentalos" not in config
    assert "model_provider" not in config

    catalog = await agent_platform_api.get("/api/agent-platform/catalog")
    codex = next(
        agent for agent in catalog.json()["agents"] if agent["id"] == "codex"
    )
    assert codex["binding"] is None


async def test_agent_platform_profile_round_trip(agent_platform_api) -> None:
    await agent_platform_api.patch(
        "/api/agent-platform/agents/codex/binding",
        json={"model": "openai/Work/gpt-5", "shortlist": ["openai/Work/gpt-5"]},
    )
    saved = await agent_platform_api.post(
        "/api/agent-platform/profiles", json={"name": "Work"}
    )
    assert saved.status_code == 201

    await agent_platform_api.patch(
        "/api/agent-platform/agents/codex/binding",
        json={"model": "", "shortlist": []},
    )
    restored = await agent_platform_api.post(
        f"/api/agent-platform/profiles/{saved.json()['id']}/apply"
    )
    assert restored.status_code == 200
    assert restored.json()["bindings"]["codex"]["model"] == "openai/Work/gpt-5"


async def test_agent_platform_update_plan_and_library_lifecycle(
    agent_platform_api,
    tmp_path: Path,
) -> None:
    plan = await agent_platform_api.get(
        "/api/agent-platform/agents/codex/update-plan"
    )
    assert plan.status_code == 200
    assert plan.json()["automatic"] is True

    created = await agent_platform_api.post(
        "/api/agent-platform/library",
        json={"kind": "skills", "name": "review", "content": "# Review\n"},
    )
    assert created.status_code == 201
    item = created.json()

    updated = await agent_platform_api.patch(
        f"/api/agent-platform/library/{item['id']}",
        json={"name": "review-2", "content": "# Review v2\n"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "review-2"
    assert updated.json()["content"] == "# Review v2\n"

    applied = await agent_platform_api.post(
        f"/api/agent-platform/agents/codex/library/{item['id']}/apply"
    )
    assert applied.status_code == 400
    assert "does not support" in applied.json()["detail"]

    deleted = await agent_platform_api.delete(
        f"/api/agent-platform/library/{item['id']}"
    )
    assert deleted.status_code == 204


async def test_agent_platform_sync_all_and_backups(agent_platform_api, tmp_path: Path) -> None:
    created = await agent_platform_api.post(
        "/api/agent-platform/library",
        json={"kind": "instructions", "name": "Rules", "content": "Always test."},
    )
    assert created.status_code == 201
    item = created.json()

    applied = await agent_platform_api.post(
        f"/api/agent-platform/agents/codex/library/{item['id']}/apply"
    )
    assert applied.status_code == 200

    backups = await agent_platform_api.get("/api/agent-platform/backups")
    assert backups.status_code == 200
    assert any(
        entry["agent_id"] == "codex" for entry in backups.json()["backups"]
    )

    synced = await agent_platform_api.post("/api/agent-platform/library/sync-all")
    assert synced.status_code == 200
    assert synced.json()["synced"] == 1
    assert synced.json()["errors"] == []

    restored = await agent_platform_api.post(
        "/api/agent-platform/agents/codex/restore"
    )
    assert restored.status_code == 200


async def test_agent_platform_restores_a_specific_backup_version(
    agent_platform_api, tmp_path: Path
) -> None:
    target = tmp_path / "AGENTS.md"
    target.write_text("old instructions\n", encoding="utf-8")
    created = await agent_platform_api.post(
        "/api/agent-platform/library",
        json={"kind": "instructions", "name": "Rules", "content": "new instructions"},
    )
    item = created.json()
    applied = await agent_platform_api.post(
        f"/api/agent-platform/agents/codex/library/{item['id']}/apply"
    )
    assert applied.status_code == 200
    assert "new instructions" in target.read_text(encoding="utf-8")

    backups = (await agent_platform_api.get("/api/agent-platform/backups")).json()[
        "backups"
    ]
    version = next(
        backup
        for backup in backups
        if backup["kind"] == "backup"
        and backup["agent_id"] == "codex"
        and backup["path"] == str(target)
    )

    restored = await agent_platform_api.post(
        f"/api/agent-platform/backups/{version['id']}/restore"
    )
    assert restored.status_code == 200
    assert target.read_text(encoding="utf-8") == "old instructions\n"


async def test_agent_platform_exports_and_imports_backup_archive(
    agent_platform_api, tmp_path: Path
) -> None:
    created = await agent_platform_api.post(
        "/api/agent-platform/library",
        json={"kind": "instructions", "name": "Rules", "content": "Archive me."},
    )
    item = created.json()
    applied = await agent_platform_api.post(
        f"/api/agent-platform/agents/codex/library/{item['id']}/apply"
    )
    assert applied.status_code == 200

    exported = await agent_platform_api.get("/api/agent-platform/backups/export")
    assert exported.status_code == 200
    archive = exported.json()
    assert archive["schema"] == "opentalos-agent-backups-v1"
    assert archive["backups"]

    imported = await agent_platform_api.post(
        "/api/agent-platform/backups/import", json=archive
    )
    assert imported.status_code == 200
    assert imported.json()["imported"] == len(archive["backups"])


async def test_agent_platform_moves_library_items(agent_platform_api) -> None:
    first = await agent_platform_api.post(
        "/api/agent-platform/library",
        json={"kind": "instructions", "name": "First", "content": "one"},
    )
    second = await agent_platform_api.post(
        "/api/agent-platform/library",
        json={"kind": "instructions", "name": "Second", "content": "two"},
    )
    assert first.status_code == 201
    assert second.status_code == 201

    moved = await agent_platform_api.post(
        f"/api/agent-platform/library/{second.json()['id']}/move",
        json={"direction": "up"},
    )
    assert moved.status_code == 200

    items = (await agent_platform_api.get("/api/agent-platform/library")).json()[
        "items"
    ]
    names = [item["name"] for item in items if item["kind"] == "instructions"]
    assert names == ["Second", "First"]


async def test_agent_platform_applies_library_item_to_multiple_agents(
    agent_platform_api,
) -> None:
    created = await agent_platform_api.post(
        "/api/agent-platform/library",
        json={
            "kind": "instructions",
            "name": "Batch rules",
            "content": "Test batch.",
        },
    )
    assert created.status_code == 201
    item = created.json()

    applied = await agent_platform_api.post(
        f"/api/agent-platform/library/{item['id']}/apply-batch",
        json={"agent_ids": ["codex", "missing-agent", "codex"]},
    )

    assert applied.status_code == 200
    payload = applied.json()
    assert payload["item_id"] == item["id"]
    assert payload["applied"] == 1
    assert [result["agent_id"] for result in payload["results"]] == [
        "codex",
        "missing-agent",
    ]
    assert payload["errors"] == [
        {
            "agent_id": "missing-agent",
            "status": "error",
            "error": "agent not found",
        }
    ]


async def test_agent_platform_masks_environment_secrets_by_default(
    agent_platform_api,
) -> None:
    created = await agent_platform_api.post(
        "/api/agent-platform/library",
        json={
            "kind": "env",
            "name": "Runtime secrets",
            "content": "OPENAI_API_KEY=sk-secret\nTOKEN=other-secret",
        },
    )
    assert created.status_code == 201
    item = created.json()
    assert item["content"] == "OPENAI_API_KEY=••••\nTOKEN=••••"
    assert item["content_encrypted"] is True

    listed = await agent_platform_api.get("/api/agent-platform/library")
    assert listed.status_code == 200
    listed_item = next(
        entry for entry in listed.json()["items"] if entry["id"] == item["id"]
    )
    assert "sk-secret" not in listed_item["content"]

    updated = await agent_platform_api.patch(
        f"/api/agent-platform/library/{item['id']}",
        json={"content": "OPENAI_API_KEY=sk-new\nTOKEN=next-secret"},
    )
    assert updated.status_code == 200
    assert updated.json()["content"] == "OPENAI_API_KEY=••••\nTOKEN=••••"

    revealed = await agent_platform_api.get(
        f"/api/agent-platform/library/{item['id']}?reveal_secret=true"
    )
    assert revealed.status_code == 200
    assert revealed.json()["content"] == (
        "OPENAI_API_KEY=sk-new\nTOKEN=next-secret"
    )
