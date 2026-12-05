"""Session state, event replay, usage, SSE, and cancellation routes."""

from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agent_runtime.supervisor import ExternalAgentSupervisor, SupervisorError
from gateway.request_log import GatewayRequestLog
from agent_runtime.sessions import (
    SessionNotFoundError,
    SessionStore,
    SessionValidationError,
    TERMINAL_STATUSES,
)


class AgentRunBody(BaseModel):
    agent_id: str = Field(min_length=1, max_length=128)
    kind: str = "external"
    turn_id: str | None = None
    parent_run_id: str | None = None
    metadata: dict[str, object] | None = None


class AgentRunEventBody(BaseModel):
    type: str = Field(pattern=r"^external\.(stdout|stderr|exited)$")
    payload: dict[str, object] = Field(default_factory=dict)


class AgentRunStartBody(BaseModel):
    command: list[str] = Field(min_length=1)
    cwd: str | None = None
    env: dict[str, str] | None = None
    use_pty: bool = True


class AgentRunFinishBody(BaseModel):
    status: str = "completed"
    exit_code: int | None = None
    error: str | None = None


def create_session_router(store: SessionStore) -> APIRouter:
    router = APIRouter(prefix="/api/sessions", tags=["sessions"])
    supervisor = ExternalAgentSupervisor(store)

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

    @router.get("/{session_id}/requests")
    async def session_requests(session_id: str) -> dict:
        require_session(session_id)
        return {
            "requests": GatewayRequestLog(store.path).list_by_session(session_id)
        }

    @router.get("/{session_id}/usage")
    @router.get("/{session_id}/usage")
    async def session_usage(session_id: str) -> dict:
        require_session(session_id)
        usage = store.usage_summary(session_id)
        return {
            "session_id": session_id,
            "currency": usage["totals"]["cost_currency"],
            **usage,
        }

    @router.post("/{session_id}/agent-runs", status_code=201)
    async def create_agent_run(session_id: str, body: AgentRunBody) -> dict:
        if store.get_session(session_id) is None:
            raise HTTPException(404, "session not found")
        try:
            run = store.create_agent_run(
                session_id,
                agent_id=body.agent_id,
                kind=body.kind,
                turn_id=body.turn_id,
                parent_run_id=body.parent_run_id,
                metadata=body.metadata,
            )
        except SessionValidationError as error:
            raise HTTPException(400, str(error)) from error
        return {"run": run}

    @router.post("/{session_id}/agent-runs/{run_id}/events", status_code=201)
    async def append_agent_run_event(
        session_id: str, run_id: str, body: AgentRunEventBody
    ) -> dict:
        run = store.get_agent_run(run_id)
        if run is None or run["session_id"] != session_id:
            raise HTTPException(404, "agent run not found")
        event = store.events.append(
            session_id,
            body.type,
            body.payload,
            turn_id=run.get("turn_id"),
            agent_run_id=run_id,
        )
        return {"event": event}

    @router.post("/{session_id}/agent-runs/{run_id}/start")
    async def start_agent_run(
        session_id: str, run_id: str, body: AgentRunStartBody
    ) -> dict:
        try:
            return supervisor.start(
                session_id,
                run_id,
                command=body.command,
                cwd=body.cwd,
                env=body.env,
                use_pty=body.use_pty,
            )
        except SupervisorError as error:
            raise HTTPException(400, str(error)) from error

    @router.post("/{session_id}/agent-runs/{run_id}/stop")
    async def stop_agent_run(session_id: str, run_id: str) -> dict:
        run = store.get_agent_run(run_id)
        if run is None or run["session_id"] != session_id:
            raise HTTPException(404, "agent run not found")
        return {"stopped": supervisor.stop(run_id)}

    @router.post("/{session_id}/agent-runs/{run_id}/finish")
    @router.post("/{session_id}/agent-runs/{run_id}/finish")
    async def finish_agent_run(
        session_id: str, run_id: str, body: AgentRunFinishBody
    ) -> dict:
        run = store.get_agent_run(run_id)
        if run is None or run["session_id"] != session_id:
            raise HTTPException(404, "agent run not found")
        try:
            finished = store.finish_agent_run(
                run_id,
                status=body.status,
                exit_code=body.exit_code,
                error=body.error,
            )
        except SessionValidationError as error:
            raise HTTPException(400, str(error)) from error
        return {"run": finished}

    @router.post("/{session_id}/cancel")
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
