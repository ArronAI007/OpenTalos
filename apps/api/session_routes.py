"""Session state, event replay, usage, SSE, and cancellation routes."""

from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from agent_runtime.sessions import (
    SessionNotFoundError,
    SessionStore,
    SessionValidationError,
    TERMINAL_STATUSES,
)


def create_session_router(store: SessionStore) -> APIRouter:
    router = APIRouter(prefix="/api/sessions", tags=["sessions"])

    def require_session(session_id: str) -> dict:
        session = store.get_session(session_id)
        if session is None:
            raise HTTPException(404, "session not found")
        return session

    @router.get("")
    async def list_sessions(
        status: str | None = None,
        task_id: str | None = None,
        limit: int = Query(50, ge=1, le=200),
    ) -> dict:
        try:
            return {
                "sessions": store.list_sessions(
                    status=status, task_id=task_id, limit=limit
                )
            }
        except SessionValidationError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/{session_id}")
    async def get_session(session_id: str) -> dict:
        return {"session": require_session(session_id)}

    @router.get("/{session_id}/events")
    async def list_events(
        session_id: str,
        after: int = Query(0, ge=0),
        limit: int = Query(200, ge=1, le=1000),
    ) -> dict:
        require_session(session_id)
        events = store.events.list_after(session_id, after=after, limit=limit)
        return {
            "events": events,
            "next_after": events[-1]["sequence"] if events else after,
        }

    @router.get("/{session_id}/events/stream")
    async def stream_events(
        request: Request,
        session_id: str,
        after: int = Query(0, ge=0),
    ) -> StreamingResponse:
        require_session(session_id)

        async def generate():
            cursor = after
            last_ping = time.monotonic()
            while True:
                if await request.is_disconnected():
                    break
                events = await asyncio.to_thread(
                    store.events.list_after, session_id, cursor, 200
                )
                for event in events:
                    cursor = event["sequence"]
                    yield _sse_event(event)
                current = await asyncio.to_thread(store.get_session, session_id)
                if (
                    current is None
                    or (current["status"] in TERMINAL_STATUSES and not events)
                ):
                    break
                now = time.monotonic()
                if now - last_ping >= 15:
                    yield ": keep-alive\n\n"
                    last_ping = now
                await asyncio.sleep(0.5)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @router.get("/{session_id}/usage")
    async def session_usage(session_id: str) -> dict:
        require_session(session_id)
        usage = store.usage_summary(session_id)
        return {
            "session_id": session_id,
            "currency": usage["totals"]["cost_currency"],
            **usage,
        }

    @router.post("/{session_id}/cancel")
    async def cancel_session(session_id: str) -> dict:
        try:
            session = store.cancel_session(session_id)
        except SessionNotFoundError as error:
            raise HTTPException(404, "session not found") from error
        except SessionValidationError as error:
            current = store.get_session(session_id)
            if current is not None and current["status"] in TERMINAL_STATUSES:
                raise HTTPException(409, f"session is already {current['status']}") from error
            raise HTTPException(400, str(error)) from error
        return {"cancelled": True, "status": session["status"]}

    return router


def _sse_event(event: dict) -> str:
    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    return (
        f"id: {event['sequence']}\n"
        "event: session\n"
        f"data: {payload}\n\n"
    )
