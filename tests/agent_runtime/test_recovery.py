from pathlib import Path

from agent_runtime.sessions import SessionStore


def test_recover_stale_sessions_marks_failed(tmp_path: Path) -> None:
    path = tmp_path / "runtime.db"
    store = SessionStore(path)
    session = store.create_session("task-1")
    store.start_session(session["id"])
    store.transition(session["id"], "tool_running")

    recovered = SessionStore(path).recover_stale()
    assert [item["id"] for item in recovered] == [session["id"]]
    assert recovered[0]["status"] == "failed"
    assert recovered[0]["error"] == "process restarted before completion"

    events = store.events.list_after(session["id"])
    assert [event["type"] for event in events][-2:] == [
        "session.failed",
        "session.recovered",
    ]


def test_recover_stale_leaves_terminal_sessions_alone(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "runtime.db")
    session = store.create_session("task-1")
    store.cancel_session(session["id"])
    assert store.recover_stale() == []
    assert store.get_session(session["id"])["status"] == "cancelled"


def test_prune_events_only_removes_terminal_history(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "runtime.db")
    terminal = store.create_session("task-1")
    store.start_session(terminal["id"], )
    store.transition(terminal["id"], "cancelled")
    active = store.create_session("task-2")
    store.start_session(active["id"])
    connection = store._connect()
    try:
        connection.execute(
            "UPDATE session_events SET created_at = '2000-01-01T00:00:00+00:00'"
        )
        connection.commit()
    finally:
        connection.close()
    assert store.prune_events(days=30) == 2
    assert store.events.list_after(terminal["id"]) == []
    assert store.events.list_after(active["id"])
