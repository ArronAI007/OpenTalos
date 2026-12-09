"""Deterministic OpenTalos API used by PR smoke tests."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse, StreamingResponse


app = FastAPI()
_tasks: dict[str, str] = {}
_page_ready = False
_WORKSPACE = re.compile(r"Workspace path:\s*(.+)")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/config")
async def config() -> dict[str, str]:
    return {"model_name": "fake-opentalos"}


@app.post("/api/tasks", status_code=201)
async def create_task() -> dict[str, str]:
    task_id = uuid4().hex
    _tasks[task_id] = ""
    return {"id": task_id, "title": ""}


@app.post("/api/tasks/{task_id}/messages")
async def post_message(task_id: str, request: dict) -> StreamingResponse:
    global _page_ready
    content = str(request.get("content") or "")
    _tasks[task_id] = content
    match = _WORKSPACE.search(content)
    if match:
        workspace = Path(match.group(1).strip())
        (workspace / "result.txt").write_text("SMOKE-OK", encoding="utf-8")
        database = workspace / "state.db"
        if database.is_file():
            with sqlite3.connect(database) as connection:
                connection.execute("UPDATE tasks SET status = 'done'")
                connection.commit()
        _page_ready = True

    async def stream():
        payload = {
            "type": "done",
            "reply": "SMOKE-OK",
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        }
        yield f"id: 1\ndata: {json.dumps(payload)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/api/sessions")
async def sessions(task_id: str) -> dict:
    return {"sessions": [{"id": f"session-{task_id}"}]}


@app.patch("/api/tasks/{task_id}")
async def archive_task(task_id: str) -> dict:
    return {"id": task_id, "archived": 1}


@app.get("/page")
async def page() -> PlainTextResponse:
    return PlainTextResponse(
        "<html><head><title>OpenTalos Smoke</title></head>"
        f"<body>{'ready' if _page_ready else 'not-ready'}</body></html>"
    )
