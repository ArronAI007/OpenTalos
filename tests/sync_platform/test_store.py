"""Sync run/state persistence (015 T013)."""

from __future__ import annotations

from sync_platform.store import SyncStore


def test_run_lifecycle_and_recent_order(tmp_path) -> None:
    store = SyncStore(tmp_path / "chat.db")
    run_id = store.start_run("webdav", "upload", version="v1")
    store.finish_run(run_id, status="ok", sha256="abc", bytes_written=10, attempts=1)
    second = store.start_run("webdav", "download", version="v1")
    store.finish_run(second, status="failed", error="x" * 900, attempts=3)
    runs = store.recent_runs(limit=10)
    assert [run["direction"] for run in runs] == ["download", "upload"]
    assert runs[0]["status"] == "failed"
    assert len(runs[0]["error"]) == 500


def test_state_round_trip(tmp_path) -> None:
    store = SyncStore(tmp_path / "chat.db")
    assert store.get_state("s3") is None
    store.set_state("s3", last_version="v2", last_sha256="abc", last_direction="upload")
    state = store.get_state("s3")
    assert state["last_version"] == "v2"
    assert state["last_direction"] == "upload"
    assert state["last_sync_at"]
