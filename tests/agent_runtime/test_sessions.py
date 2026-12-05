from pathlib import Path

import pytest

from agent_runtime.sessions import SessionValidationError, SessionStore


def test_session_lifecycle_and_turn(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "runtime.db")
    session = store.create_session("task-1", agent_id="react")
    assert session["status"] == "idle"
    assert session["usage"]["totals"]["total_tokens"] == 0

    running = store.start_session(session["id"])
    assert running["status"] == "running"
    tool = store.transition(session["id"], "tool_running")
    assert tool["status"] == "tool_running"
    back = store.transition(session["id"], "running")
    assert back["status"] == "running"

    turn = store.start_turn(session["id"])
    assert turn["ordinal"] == 1
    store.finish_turn(session["id"], turn["id"])
    completed = store.transition(session["id"], "completed")
    assert completed["status"] == "completed"
    assert completed["ended_at"] is not None

    events = store.events.list_after(session["id"])
    assert [event["type"] for event in events] == [
        "session.started",
        "session.status_changed",
        "session.status_changed",
        "turn.started",
        "turn.completed",
        "session.completed",
    ]


def test_invalid_transition_is_rejected(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "runtime.db")
    session = store.create_session("task-1")
    with pytest.raises(SessionValidationError):
        store.transition(session["id"], "completed")
    store.cancel_session(session["id"])
    with pytest.raises(SessionValidationError):
        store.cancel_session(session["id"])


def test_ensure_for_task_reuses_live_session_and_replaces_terminal(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "runtime.db")
    first = store.ensure_for_task("task-1")
    assert store.ensure_for_task("task-1")["id"] == first["id"]
    store.start_session(first["id"])
    store.transition(first["id"], "completed")
    second = store.ensure_for_task("task-1")
    assert second["id"] != first["id"]
    assert second["status"] == "idle"


def test_agent_run_lifecycle(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "runtime.db")
    session = store.create_session("task-1")
    run = store.create_agent_run(
        session["id"], agent_id="react", turn_id="turn-1", metadata={"v": 1}
    )
    assert run["status"] == "starting"
    finished = store.finish_agent_run(run["id"], exit_code=0)
    assert finished["status"] == "completed"
    assert finished["exit_code"] == 0
    assert finished["metadata"] == {"v": 1}


def test_usage_projection_accumulates_valid_requests(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "runtime.db")
    session = store.create_session("task-1")
    store.record_usage(
        session["id"],
        model="mock-model",
        input_tokens=100,
        output_tokens=20,
        cached_tokens=5,
        reasoning_tokens=2,
        cost_usd=0.01,
    )
    store.record_usage(
        session["id"],
        model="mock-model",
        input_tokens=50,
        output_tokens=10,
        cost_usd=0.005,
    )
    usage = store.usage_summary(session["id"])
    assert usage["currency"] == "USD"
    assert usage["totals"] == {
        "input_tokens": 150,
        "output_tokens": 30,
        "cached_tokens": 5,
        "reasoning_tokens": 2,
        "total_tokens": 180,
        "cost_usd": 0.015,
        "cost_currency": "USD",
        "requests": 2,
    }
    assert usage["breakdown"][0]["model"] == "mock-model"
