import threading
from pathlib import Path

import pytest

from agent_runtime.events import SessionEventStore
from agent_runtime.sessions import SessionStore
from storage.sqlite import connect


def _session(tmp_path: Path) -> tuple[SessionStore, str]:
    store = SessionStore(tmp_path / "runtime.db")
    return store, store.create_session("task-1")["id"]


def test_events_have_monotonic_sequence_and_payload(tmp_path: Path) -> None:
    store, session_id = _session(tmp_path)
    first = store.events.append(session_id, "session.started", {"step": 1})
    second = store.events.append(
        session_id,
        "tool.started",
        {"tool": "shell"},
        turn_id="turn-1",
        agent_run_id="run-1",
        request_id="req-1",
    )

    assert first["sequence"] == 1
    assert second["sequence"] == 2
    assert store.events.list_after(session_id, after=1) == [second]
    assert store.events.latest_sequence(session_id) == 2
    assert second["payload"] == {"tool": "shell"}


def test_events_from_parallel_writers_keep_unique_sequences(tmp_path: Path) -> None:
    store, session_id = _session(tmp_path)
    errors: list[BaseException] = []

    def write() -> None:
        try:
            for _ in range(20):
                store.events.append(session_id, "tool.finished", {"ok": True})
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=write) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    events = store.events.list_after(session_id, limit=1000)
    assert len(events) == 80
    assert [event["sequence"] for event in events] == list(range(1, 81))


def test_events_require_valid_cursor(tmp_path: Path) -> None:
    store, session_id = _session(tmp_path)
    with pytest.raises(ValueError):
        store.events.list_after(session_id, after=-1)
    with pytest.raises(ValueError):
        store.events.list_after(session_id, limit=0)
