"""HTTP routes for read-only local coding-Agent session history."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Query

from agent_platform.sessions import LocalSessionNotFoundError, LocalSessionService
from gateway.request_log import GatewayRequestLog


def create_local_session_router(
    service: LocalSessionService,
    usage_log: GatewayRequestLog | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/local-sessions", tags=["local-sessions"])

    def with_tokens(payload: dict) -> dict:
        if usage_log is None:
            return payload
        tokens = usage_log.session_tokens_by_session()
        for item in payload.get("sessions", []):
            value = tokens.get((item.get("source_name", ""), item["session_id"]))
            item["tokens"] = value
            item["tokens_missing"] = value is None
        return payload

    @router.get("")
    async def sessions(
        source: str | None = None,
        q: str | None = None,
        limit: int = Query(250, ge=1, le=1000),
    ) -> dict:
        payload = await asyncio.to_thread(
            service.list_sessions_fast,
            source=source,
            query=q,
            limit=limit,
        )
        return with_tokens(payload)

    @router.get("/{source}/{session_id}")
    async def session(source: str, session_id: str) -> dict:
        try:
            return await asyncio.to_thread(service.get_session, source, session_id)
        except LocalSessionNotFoundError as error:
            raise HTTPException(404, "local Agent session not found") from error

    return router


__all__ = ["create_local_session_router"]
