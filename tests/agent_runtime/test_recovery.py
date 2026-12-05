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
