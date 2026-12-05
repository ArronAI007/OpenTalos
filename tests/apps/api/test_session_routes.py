from pathlib import Path

import httpx
import pytest

from db import ChatStore
from main import create_app
from model_platform.control_plane import ControlPlaneStore
from runtime import ChatRuntime


@pytest.fixture
async def session_api(tmp_path: Path):
    db_path = tmp_path / "chat.db"
    runtime = ChatRuntime(ChatStore(db_path), trace_dir=tmp_path / "traces")
    app = create_app(
        runtime,
        eval_cases_path=tmp_path / "eval_cases.json",
        model_control_store=ControlPlaneStore(db_path),
    )
    store = app.state.session_store
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield client, store


async def test_session_state_events_usage_and_cancel(session_api) -> None:
    client, store = session_api
    session = store.create_session("task-1", agent_id="react")
    store.start_session(session["id"])
    turn = store.start_turn(session["id"])
    store.finish_turn(session["id"], turn["id"])

    response = await client.get(f"/api/sessions/{session['id']}")
    assert response.status_code == 200
    body = response.json()["session"]
    assert body["status"] == "running"
    assert body["current_turn_id"] == turn["id"]
    assert body["usage"]["totals"]["total_tokens"] == 0

    events = await client.get(f"/api/sessions/{session['id']}/events?after=0")
    assert events.status_code == 200
    payload = events.json()
    assert [event["type"] for event in payload["events"]] == [
        "session.started",
        "turn.started",
        "turn.completed",
    ]
    assert payload["next_after"] == 3

    usage = await client.get(f"/api/sessions/{session['id']}/usage")
    assert usage.status_code == 200
    assert usage.json()["totals"]["total_tokens"] == 0

    cancelled = await client.post(f"/api/sessions/{session['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    again = await client.post(f"/api/sessions/{session['id']}/cancel")
    assert again.status_code == 409


async def test_session_list_and_filters(session_api) -> None:
    client, store = session_api
    first = store.create_session("task-1")
    second = store.create_session("task-2")
    store.cancel_session(second["id"])

    listed = await client.get("/api/sessions")
    assert listed.status_code == 200
    assert len(listed.json()["sessions"]) == 2

    filtered = await client.get("/api/sessions", params={"status": "cancelled"})
    assert [item["id"] for item in filtered.json()["sessions"]] == [second["id"]]
    by_task = await client.get("/api/sessions", params={"task_id": "task-1"})
    assert [item["id"] for item in by_task.json()["sessions"]] == [first["id"]]

    invalid = await client.get("/api/sessions", params={"status": "broken"})
    assert invalid.status_code == 400


async def test_session_not_found_and_validation(session_api) -> None:
    client, _store = session_api
    assert (await client.get("/api/sessions/missing")).status_code == 404
    assert (await client.get("/api/sessions/missing/events")).status_code == 404
    assert (await client.get("/api/sessions/missing/usage")).status_code == 404
    assert (await client.post("/api/sessions/missing/cancel")).status_code == 404
    assert (
        await client.get("/api/sessions", params={"limit": 0})
    ).status_code == 422


async def test_session_event_stream_replays_terminal_history(session_api) -> None:
    client, store = session_api
    session = store.create_session("task-1")
    store.start_session(session["id"])
    store.transition(session["id"], "completed")

    response = await client.get(f"/api/sessions/{session['id']}/events/stream")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    text = response.text
    assert "event: session" in text
    assert "session.started" in text
    assert "session.completed" in text
    assert "id: 1" in text


async def test_stale_sessions_are_failed_on_app_start(tmp_path: Path) -> None:
    db_path = tmp_path / "chat.db"
    runtime = ChatRuntime(ChatStore(db_path), trace_dir=tmp_path / "traces")
    from agent_runtime.sessions import SessionStore

    previous = SessionStore(db_path)
    session = previous.create_session("task-1")
    previous.start_session(session["id"])

    app = create_app(
        runtime,
        eval_cases_path=tmp_path / "eval_cases.json",
        model_control_store=ControlPlaneStore(db_path),
    )
    recovered = app.state.session_store.get_session(session["id"])
    assert recovered["status"] == "failed"
    assert recovered["error"] == "process restarted before completion"
