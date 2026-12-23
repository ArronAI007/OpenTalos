import json
from pathlib import Path

import pytest

from agent_platform.catalog import AgentDefinition
from agent_platform.config import AgentConfigError, AgentConfigManager
from agent_platform.store import AgentPlatformStore


def _definition(tmp_path: Path, config_format: str = "json-env") -> AgentDefinition:
    return AgentDefinition(
        id="demo",
        name="Demo Agent",
        commands=("demo",),
        config_paths={p: (str(tmp_path / "settings.json"),) for p in ("darwin", "linux", "win32")},
        config_format=config_format,
        compatibility="native",
        compatibility_path="Native adapter",
        install_hint="npm install -g demo",
        update_plan={},
        resource_paths={},
        catalog_source="test",
    )


def test_json_config_preview_and_apply_preserve_user_keys(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    config.write_text(
        json.dumps({"theme": "dark", "env": {"KEEP": "yes"}}, indent=4) + "\n",
        encoding="utf-8",
    )
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = _definition(tmp_path)

    preview = manager.preview(definition, model="group/coding")

    assert preview["changed"] is True
    assert "group/coding" in preview["after"]

    result = manager.apply(definition, model="group/coding")
    payload = json.loads(config.read_text(encoding="utf-8"))

    assert result["status"] == "ok"
    assert payload["theme"] == "dark"
    assert payload["env"]["KEEP"] == "yes"
    assert payload["env"]["ANTHROPIC_MODEL"] == "group/coding"
    assert payload["env"]["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:3421/v1"
    assert payload["env"]["ANTHROPIC_AUTH_TOKEN"] == "opentalos-local"


def test_codex_toml_updates_top_level_model_and_provider_block(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    config.write_text(
        'approval_policy = "never"\nmodel = "old"\n\n[features]\nweb_search = true\n',
        encoding="utf-8",
    )
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = _definition(tmp_path, config_format="codex-toml")

    manager.apply(definition, model="group/coding")
    rendered = config.read_text(encoding="utf-8")

    assert 'approval_policy = "never"' in rendered
    assert 'model = "group/coding"' in rendered
    assert 'model_provider = "opentalos"' in rendered
    assert "[features]" in rendered
    assert "[model_providers.opentalos]" in rendered
    assert 'base_url = "http://127.0.0.1:3421/v1"' in rendered
    assert 'X-OpenTalos-Client = "codex"' in rendered


def test_failed_atomic_replace_rolls_back_without_partial_write(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    original = b'{"theme": "dark"}\n'
    config.write_bytes(original)
    store = AgentPlatformStore(tmp_path / "platform.db")

    def fail_replace(_source, _destination):
        raise OSError("disk full")

    manager = AgentConfigManager(
        store,
        gateway_url="http://127.0.0.1:3421/v1",
        replace=fail_replace,
    )

    with pytest.raises(AgentConfigError, match="disk full"):
        manager.apply(_definition(tmp_path), model="group/coding")

    assert config.read_bytes() == original
    transactions = store.list_transactions("demo")
    assert transactions[0]["status"] == "failed"


def test_restore_recovers_exact_original_bytes_and_removes_created_file(
    tmp_path: Path,
) -> None:
    config = tmp_path / "settings.json"
    original = b'{\n  "theme": "dark"\n}\n'
    config.write_bytes(original)
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = _definition(tmp_path)

    manager.apply(definition, model="group/coding")
    manager.restore("demo")

    assert config.read_bytes() == original

    created_config = tmp_path / "created.json"
    created_definition = AgentDefinition(
        **{
            **definition.__dict__,
            "id": "created",
            "config_paths": {p: (str(created_config),) for p in ("darwin", "linux", "win32")},
        }
    )
    manager.apply(created_definition, model="group/coding")
    assert created_config.exists()
    manager.restore("created")
    assert created_config.exists() is False


def test_library_instructions_use_managed_block_without_removing_user_content(
    tmp_path: Path,
) -> None:
    config = tmp_path / "settings.json"
    instructions = tmp_path / "AGENTS.md"
    config.write_text("{}\n", encoding="utf-8")
    instructions.write_text("# User instructions\n\nKeep me.\n", encoding="utf-8")
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    base = _definition(tmp_path)
    definition = AgentDefinition(
        **{
            **base.__dict__,
            "resource_paths": {"instructions": str(instructions)},
        }
    )
    item = store.create_library_item(
        kind="instructions",
        name="Team rules",
        content="Always run tests.",
    )

    applied = manager.apply_library_item(definition, item)
    rendered = instructions.read_text(encoding="utf-8")

    assert applied["path"] == str(instructions)
    assert "Keep me." in rendered
    assert "Always run tests." in rendered
    assert "BEGIN OPENTALOS" in rendered

    manager.remove_library_item(definition, item["id"])
    assert instructions.read_text(encoding="utf-8") == "# User instructions\n\nKeep me.\n"


def test_library_mcp_server_is_merged_and_removed_from_json(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    config.write_text('{"owned": true}\n', encoding="utf-8")
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = _definition(tmp_path)
    item = store.create_library_item(
        kind="mcp",
        name="docs",
        content="",
        metadata={"command": "docs-mcp", "args": ["--stdio"]},
    )

    manager.apply_library_item(definition, item)
    payload = json.loads(config.read_text(encoding="utf-8"))

    assert payload["owned"] is True
    key = next(iter(payload["mcpServers"]))
    assert key.startswith("opentalos-docs-")
    assert payload["mcpServers"][key]["command"] == "docs-mcp"

    manager.remove_library_item(definition, item["id"])
    assert json.loads(config.read_text(encoding="utf-8")) == {"owned": True}


def test_library_command_is_written_to_a_namespaced_native_file(
    tmp_path: Path,
) -> None:
    config = tmp_path / "settings.json"
    config.write_text("{}\n", encoding="utf-8")
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    base = _definition(tmp_path)
    definition = AgentDefinition(
        **{
            **base.__dict__,
            "resource_paths": {
                "commands": str(tmp_path / "commands" / "{name}.md")
            },
        }
    )
    item = store.create_library_item(
        kind="commands",
        name="review-pr",
        content="Review the current pull request.",
    )

    manager.apply_library_item(definition, item)

    target = tmp_path / "commands" / "review-pr.md"
    assert target.read_text(encoding="utf-8") == "Review the current pull request."
    manager.remove_library_item(definition, item["id"])
    assert not target.exists()


def test_pi_models_json_preserves_other_providers_and_adds_opentalos(tmp_path: Path) -> None:
    config = tmp_path / "models.json"
    config.write_text(
        json.dumps({"providers": {"existing": {"baseUrl": "https://example.test/v1"}}}),
        encoding="utf-8",
    )
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = AgentDefinition(
        id="pi",
        name="Pi",
        commands=("pi",),
        config_paths={p: (str(config),) for p in ("darwin", "linux", "win32")},
        config_format="pi-models-json",
        compatibility="native",
        compatibility_path="Native adapter",
        install_hint="pi",
        update_plan={},
        resource_paths={},
        catalog_source="test",
    )

    manager.apply(definition, model="group/coding")

    payload = json.loads(config.read_text(encoding="utf-8"))
    assert payload["providers"]["existing"]["baseUrl"] == "https://example.test/v1"
    provider = payload["providers"]["opentalos"]
    assert provider["baseUrl"] == "http://127.0.0.1:3421/v1"
    assert provider["api"] == "openai-completions"
    assert provider["apiKey"] == "opentalos-local"
    assert provider["headers"]["X-OpenTalos-Client"] == "pi"
    assert provider["models"][0]["id"] == "group/coding"


def _resource_definition(tmp_path: Path, *, config_format: str, config: Path, kind: str) -> AgentDefinition:
    return AgentDefinition(
        id=f"demo-{kind}",
        name=f"Demo {kind}",
        commands=("demo",),
        config_paths={p: (str(config),) for p in ("darwin", "linux", "win32")},
        config_format=config_format,
        compatibility="native",
        compatibility_path="Native adapter",
        install_hint="demo",
        update_plan={},
        resource_paths={kind: str(config)},
        catalog_source="test",
    )


def test_claude_env_resource_merges_and_removes_only_its_keys(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    config.write_text(
        json.dumps({"theme": "dark", "env": {"KEEP": "yes"}}),
        encoding="utf-8",
    )
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = _resource_definition(
        tmp_path, config_format="claude-settings", config=config, kind="env"
    )
    item = store.create_library_item(kind="env", name="vars", content="A=1\nB=two")

    manager.apply_library_item(definition, item)
    payload = json.loads(config.read_text(encoding="utf-8"))
    assert payload["theme"] == "dark"
    assert payload["env"] == {"KEEP": "yes", "A": "1", "B": "two"}

    manager.remove_library_item(definition, item["id"])
    payload = json.loads(config.read_text(encoding="utf-8"))
    assert payload["env"] == {"KEEP": "yes"}


def test_claude_hooks_resource_merges_and_removes_its_entry(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    config.write_text(
        json.dumps(
            {
                "hooks": {
                    "PostToolUse": [
                        {
                            "matcher": "Bash",
                            "hooks": [{"type": "command", "command": "user-hook"}],
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = _resource_definition(
        tmp_path, config_format="claude-settings", config=config, kind="hooks"
    )
    item = store.create_library_item(
        kind="hooks",
        name="notify",
        content=json.dumps(
            {"event": "PostToolUse", "command": "echo done", "matcher": "Edit"}
        ),
    )

    manager.apply_library_item(definition, item)
    payload = json.loads(config.read_text(encoding="utf-8"))
    entries = payload["hooks"]["PostToolUse"]
    assert len(entries) == 2
    assert entries[-1]["hooks"][0]["command"] == "echo done"

    manager.remove_library_item(definition, item["id"])
    payload = json.loads(config.read_text(encoding="utf-8"))
    entries = payload["hooks"]["PostToolUse"]
    assert len(entries) == 1
    assert entries[0]["hooks"][0]["command"] == "user-hook"


def test_codex_env_resources_share_the_environment_table_and_remove_cleanly(
    tmp_path: Path,
) -> None:
    config = tmp_path / "config.toml"
    config.write_text('model = "gpt-5"\n\n[features]\nweb_search = true\n', encoding="utf-8")
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = _resource_definition(
        tmp_path, config_format="codex-toml", config=config, kind="env"
    )
    first = store.create_library_item(kind="env", name="first", content="A=1\nB=two")
    second = store.create_library_item(kind="env", name="second", content="C=three")

    manager.apply_library_item(definition, first)
    manager.apply_library_item(definition, second)
    import tomllib

    payload = tomllib.loads(config.read_text(encoding="utf-8"))
    assert payload["model"] == "gpt-5"
    assert payload["features"]["web_search"] is True
    assert payload["shell_environment_policy"]["set"] == {
        "A": "1",
        "B": "two",
        "C": "three",
    }

    manager.remove_library_item(definition, first["id"])
    payload = tomllib.loads(config.read_text(encoding="utf-8"))
    assert payload["shell_environment_policy"]["set"] == {"C": "three"}


def test_codex_hooks_json_resource_merges_and_removes(tmp_path: Path) -> None:
    config = tmp_path / "hooks.json"
    config.write_text(
        json.dumps(
            {
                "hooks": {
                    "PostToolUse": [
                        {"hooks": [{"type": "command", "command": "user-hook"}]}
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = _resource_definition(
        tmp_path, config_format="codex-toml", config=config, kind="hooks"
    )
    item = store.create_library_item(
        kind="hooks",
        name="notify",
        content=json.dumps({"event": "PostToolUse", "command": "echo done"}),
    )

    manager.apply_library_item(definition, item)
    payload = json.loads(config.read_text(encoding="utf-8"))
    assert len(payload["hooks"]["PostToolUse"]) == 2

    manager.remove_library_item(definition, item["id"])
    payload = json.loads(config.read_text(encoding="utf-8"))
    assert len(payload["hooks"]["PostToolUse"]) == 1
    assert payload["hooks"]["PostToolUse"][0]["hooks"][0]["command"] == "user-hook"


def test_gemini_hooks_use_millisecond_timeouts(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = _resource_definition(
        tmp_path, config_format="gemini-settings", config=config, kind="hooks"
    )
    item = store.create_library_item(
        kind="hooks",
        name="gemini-hook",
        content=json.dumps(
            {"event": "AfterTool", "command": "echo done", "timeout": 2}
        ),
    )

    manager.apply_library_item(definition, item)
    payload = json.loads(config.read_text(encoding="utf-8"))
    assert payload["hooks"]["AfterTool"][0]["hooks"][0]["timeout"] == 2000


def test_pi_env_extension_merges_and_removes_variables(tmp_path: Path) -> None:
    models = tmp_path / "models.json"
    extension = tmp_path / "extensions" / "opentalos-env.ts"
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = AgentDefinition(
        id="pi",
        name="Pi",
        commands=("pi",),
        config_paths={p: (str(models),) for p in ("darwin", "linux", "win32")},
        config_format="pi-models-json",
        compatibility="native",
        compatibility_path="Native adapter",
        install_hint="pi",
        update_plan={},
        resource_paths={"env": str(extension)},
        catalog_source="test",
    )
    first = store.create_library_item(kind="env", name="first", content="A=1")
    second = store.create_library_item(kind="env", name="second", content="B=2")

    manager.apply_library_item(definition, first)
    manager.apply_library_item(definition, second)
    text = extension.read_text(encoding="utf-8")
    assert "OPENTALOS" in text
    assert '"A":"1"' in text
    assert '"B":"2"' in text

    manager.remove_library_item(definition, first["id"])
    text = extension.read_text(encoding="utf-8")
    assert '"A":"1"' not in text
    assert '"B":"2"' in text

    manager.remove_library_item(definition, second["id"])
    assert extension.exists() is False


def test_multiple_instruction_items_coexist_and_remove_independently(tmp_path: Path) -> None:
    config = tmp_path / "AGENTS.md"
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = _resource_definition(
        tmp_path, config_format="codex-toml", config=config, kind="instructions"
    )
    first = store.create_library_item(
        kind="instructions", name="Team rules", content="Always test."
    )
    second = store.create_library_item(
        kind="instructions", name="Style", content="Use tabs."
    )

    manager.apply_library_item(definition, first)
    manager.apply_library_item(definition, second)
    text = config.read_text(encoding="utf-8")
    assert "Always test." in text
    assert "Use tabs." in text

    manager.remove_library_item(definition, first["id"])
    text = config.read_text(encoding="utf-8")
    assert "Always test." not in text
    assert "Use tabs." in text


def test_skill_directory_library_item_writes_and_removes_all_text_files(
    tmp_path: Path,
) -> None:
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    skill_target = tmp_path / "skills" / "reviewer" / "SKILL.md"
    definition = AgentDefinition(
        id="claude-skill",
        name="Claude Skill",
        commands=("claude",),
        config_paths={p: (str(tmp_path / "settings.json"),) for p in ("darwin", "linux", "win32")},
        config_format="claude-settings",
        compatibility="native",
        compatibility_path="Native adapter",
        install_hint="claude",
        update_plan={},
        resource_paths={"skills": str(skill_target)},
        catalog_source="test",
    )
    item = store.create_library_item(
        kind="skills",
        name="reviewer",
        content="# Reviewer\n\nReview code.",
        metadata={
            "files": [
                {"path": "SKILL.md", "content": "# Reviewer\n\nReview code."},
                {"path": "scripts/check.py", "content": "print('check')\n"},
            ]
        },
    )

    manager.apply_library_item(definition, item)

    assert (tmp_path / "skills" / "reviewer" / "SKILL.md").is_file()
    assert (tmp_path / "skills" / "reviewer" / "scripts" / "check.py").is_file()

    manager.remove_library_item(definition, item["id"])

    assert not (tmp_path / "skills" / "reviewer" / "SKILL.md").exists()
    assert not (tmp_path / "skills" / "reviewer" / "scripts" / "check.py").exists()


def test_skill_directory_preserves_binary_files_and_empty_directories(
    tmp_path: Path,
) -> None:
    import base64

    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    skill_target = tmp_path / "skills" / "binary" / "SKILL.md"
    definition = AgentDefinition(
        id="claude-binary-skill",
        name="Claude Binary Skill",
        commands=("claude",),
        config_paths={p: (str(tmp_path / "settings.json"),) for p in ("darwin", "linux", "win32")},
        config_format="claude-settings",
        compatibility="native",
        compatibility_path="Native adapter",
        install_hint="claude",
        update_plan={},
        resource_paths={"skills": str(skill_target)},
        catalog_source="test",
    )
    item = store.create_library_item(
        kind="skills",
        name="binary",
        content="# Binary\n",
        metadata={
            "files": [
                {"path": "SKILL.md", "content": "# Binary\n"},
                {
                    "path": "assets/icon.bin",
                    "content_b64": base64.b64encode(b"\x00\x01\x02").decode("ascii"),
                },
            ],
            "directories": ["assets", "assets/empty"],
        },
    )

    manager.apply_library_item(definition, item)
    skill_dir = tmp_path / "skills" / "binary"
    assert (skill_dir / "assets" / "icon.bin").read_bytes() == b"\x00\x01\x02"
    assert (skill_dir / "assets" / "empty").is_dir()

    manager.remove_library_item(definition, item["id"])
    assert not (skill_dir / "assets" / "icon.bin").exists()
    assert not (skill_dir / "assets" / "empty").exists()


def test_pi_hooks_extension_merges_and_removes_hooks(tmp_path: Path) -> None:
    models = tmp_path / "models.json"
    extension = tmp_path / "extensions" / "opentalos-hooks.ts"
    store = AgentPlatformStore(tmp_path / "platform.db")
    manager = AgentConfigManager(store, gateway_url="http://127.0.0.1:3421/v1")
    definition = AgentDefinition(
        id="pi-hooks",
        name="Pi Hooks",
        commands=("pi",),
        config_paths={p: (str(models),) for p in ("darwin", "linux", "win32")},
        config_format="pi-models-json",
        compatibility="native",
        compatibility_path="Native adapter",
        install_hint="pi",
        update_plan={},
        resource_paths={"hooks": str(extension)},
        catalog_source="test",
    )
    first = store.create_library_item(
        kind="hooks",
        name="first",
        content=json.dumps({"event": "PostToolUse", "command": "echo first"}),
    )
    second = store.create_library_item(
        kind="hooks",
        name="second",
        content=json.dumps({"event": "Stop", "command": "echo second"}),
    )

    manager.apply_library_item(definition, first)
    manager.apply_library_item(definition, second)
    text = extension.read_text(encoding="utf-8")
    assert '"event":"tool_result"' in text
    assert '"event":"turn_end"' in text
    assert "echo first" in text

    manager.remove_library_item(definition, first["id"])
    text = extension.read_text(encoding="utf-8")
    assert "echo first" not in text
    assert "echo second" in text

    manager.remove_library_item(definition, second["id"])
    assert extension.exists() is False
