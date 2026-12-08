"""Agent configuration snapshots restored on quit (015 T029/T031)."""

from __future__ import annotations

from pathlib import Path

from apps.desktop.snapshot import AgentSnapshot


def test_capture_and_restore_round_trip(tmp_path: Path) -> None:
    config = tmp_path / "agents" / "demo.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"original": true}')
    snapshotter = AgentSnapshot(tmp_path / "data", {"demo": config})
    snapshot = snapshotter.capture()
    config.write_text('{"changed": true}')
    restored = snapshotter.restore(snapshot)
    assert restored["restored"] == 1
    assert config.read_text() == '{"original": true}'


def test_restore_removes_files_created_after_capture(tmp_path: Path) -> None:
    missing = tmp_path / "agents" / "created.json"
    snapshotter = AgentSnapshot(tmp_path / "data", {"created": missing})
    snapshot = snapshotter.capture()
    missing.parent.mkdir(parents=True, exist_ok=True)
    missing.write_text("{}")
    snapshotter.restore(snapshot)
    assert not missing.exists()


def test_restore_without_snapshot_is_a_noop(tmp_path: Path) -> None:
    snapshotter = AgentSnapshot(tmp_path / "data", {"demo": tmp_path / "demo.json"})
    assert snapshotter.restore()["restored"] == 0
