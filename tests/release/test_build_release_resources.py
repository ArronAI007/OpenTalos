from pathlib import Path

from scripts.build_release import _copy_specs_resources


def test_specs_resource_falls_back_to_tracked_agent_catalog(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    fixture = repo / "tests" / "fixtures" / "magpie_parity" / "agent-catalog.json"
    fixture.parent.mkdir(parents=True)
    fixture.write_text('{"source": "fixture", "agents": ["Codex"]}', encoding="utf-8")
    resources = tmp_path / "resources"

    _copy_specs_resources(resources, repo_root=repo)

    target = resources / "specs" / "007-magpie-python-parity" / "agent-catalog.json"
    assert target.is_file()
    assert target.read_text(encoding="utf-8") == fixture.read_text(encoding="utf-8")


def test_specs_resource_prefers_full_specs_directory_when_present(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    specs = repo / "specs" / "007-magpie-python-parity"
    specs.mkdir(parents=True)
    (specs / "agent-catalog.json").write_text(
        '{"source": "specs", "agents": ["Codex"]}', encoding="utf-8"
    )
    resources = tmp_path / "resources"

    _copy_specs_resources(resources, repo_root=repo)

    target = resources / "specs" / "007-magpie-python-parity" / "agent-catalog.json"
    assert target.is_file()
    assert "specs" in target.read_text(encoding="utf-8")
