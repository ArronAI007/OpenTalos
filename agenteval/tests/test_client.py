from __future__ import annotations

import json

import httpx

from agenteval.client import OpenTalosClient


def _sse(*events: dict) -> bytes:
    return "".join(
        f"id: {index}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
        for index, event in enumerate(events, start=1)
    ).encode()


async def test_run_turn_collects_reply_session_usage_and_tools() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "POST" and request.url.path == "/api/tasks":
            return httpx.Response(201, json={"id": "task-1", "title": ""})
        if request.method == "POST" and request.url.path == "/api/tasks/task-1/messages":
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=_sse(
                    {
                        "type": "tool_call",
                        "call_id": "call-1",
                        "name": "read",
                        "arguments": {"path": "README.md"},
                    },
                    {
                        "type": "tool_result",
                        "call_id": "call-1",
                        "name": "read",
                        "ok": True,
                        "result": "contents",
                    },
                    {
                        "type": "done",
                        "reply": "OPEN-TALOS-EVAL-OK",
                        "usage": {"total_tokens": 42, "cost": 0.001},
                    },
                ),
            )
        if request.method == "GET" and request.url.path == "/api/sessions":
            assert request.url.params["task_id"] == "task-1"
            return httpx.Response(200, json={"sessions": [{"id": "session-1"}]})
        if request.method == "PATCH" and request.url.path == "/api/tasks/task-1":
            assert json.loads(request.content) == {"archived": True}
            return httpx.Response(200, json={"id": "task-1", "archived": 1})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    http = httpx.AsyncClient(
        base_url="http://opentalos.test",
        transport=httpx.MockTransport(handler),
    )
    client = OpenTalosClient("http://opentalos.test", http_client=http)

    result = await client.run_turn("smoke", timeout_seconds=5)
    await http.aclose()

    assert result.task_id == "task-1"
    assert result.session_id == "session-1"
    assert result.reply == "OPEN-TALOS-EVAL-OK"
    assert result.status == "completed"
    assert result.usage["total_tokens"] == 42
    assert result.tool_calls[0].name == "read"
    assert result.tool_calls[0].ok is True
    assert result.tool_calls[0].turn_index == 0
    assert result.turns[0].reply == "OPEN-TALOS-EVAL-OK"
    assert any(
        request.method == "PATCH" and request.url.path == "/api/tasks/task-1"
        for request in requests
    )


async def test_run_turn_preserves_open_talos_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/tasks":
            return httpx.Response(201, json={"id": "task-2"})
        if request.method == "POST" and request.url.path == "/api/tasks/task-2/messages":
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=_sse({"type": "error", "message": "model unavailable"}),
            )
        if request.method == "GET" and request.url.path == "/api/sessions":
            return httpx.Response(200, json={"sessions": [{"id": "session-2"}]})
        if request.method == "PATCH":
            return httpx.Response(200, json={})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    http = httpx.AsyncClient(
        base_url="http://opentalos.test",
        transport=httpx.MockTransport(handler),
    )
    result = await OpenTalosClient(
        "http://opentalos.test", http_client=http
    ).run_turn("smoke", timeout_seconds=5)
    await http.aclose()

    assert result.status == "failed"
    assert result.error == "model unavailable"
    assert result.session_id == "session-2"


async def test_run_turn_reports_task_creation_failure() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="offline")

    http = httpx.AsyncClient(
        base_url="http://opentalos.test",
        transport=httpx.MockTransport(handler),
    )
    result = await OpenTalosClient(
        "http://opentalos.test", http_client=http
    ).run_turn("smoke", timeout_seconds=5)
    await http.aclose()

    assert result.status == "failed"
    assert result.task_id == ""
    assert "could not create OpenTalos task" in (result.error or "")


async def test_run_turns_reuses_one_task_and_stops_after_success() -> None:
    posted_messages: list[dict] = []
    create_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal create_count
        if request.method == "POST" and request.url.path == "/api/tasks":
            create_count += 1
            return httpx.Response(201, json={"id": "task-multi"})
        if request.method == "POST" and request.url.path == "/api/tasks/task-multi/messages":
            posted_messages.append(json.loads(request.content))
            reply = "turn-one" if len(posted_messages) == 1 else "turn-two"
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=_sse(
                    {
                        "type": "done",
                        "reply": reply,
                        "usage": {"total_tokens": 3},
                    }
                ),
            )
        if request.method == "GET" and request.url.path == "/api/sessions":
            return httpx.Response(200, json={"sessions": [{"id": "session-multi"}]})
        if request.method == "PATCH":
            return httpx.Response(200, json={})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    http = httpx.AsyncClient(
        base_url="http://opentalos.test",
        transport=httpx.MockTransport(handler),
    )
    result = await OpenTalosClient(
        "http://opentalos.test", http_client=http
    ).run_turns(["first", "second"], timeout_seconds=5)
    await http.aclose()

    assert create_count == 1
    assert posted_messages == [{"content": "first"}, {"content": "second"}]
    assert result.task_id == "task-multi"
    assert result.session_id == "session-multi"
    assert result.reply == "turn-two"
    assert [turn.reply for turn in result.turns] == ["turn-one", "turn-two"]
    assert result.usage["total_tokens"] == 6
