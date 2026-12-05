"""Capability manifest and per-session policy routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from agent_runtime.capabilities import (
    CapabilityStore,
    CapabilityValidationError,
)
from agent_runtime.sessions import SessionNotFoundError, SessionStore, SessionValidationError


class CapabilityUpdate(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    enabled: bool
    approval: str | None = None
    sandbox: str | None = None


class CapabilityUpdateBody(BaseModel):
    capabilities: list[CapabilityUpdate] = Field(min_length=1)


def create_capability_router(session_store: SessionStore) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["capabilities"])
    store = CapabilityStore(session_store.path)

    @router.get("/capabilities")
    async def manifest() -> dict:
        return {"capabilities": store.manifest()}

    @router.get("/sessions/{session_id}/capabilities")
    async def session_policy(session_id: str) -> dict:
        if session_store.get_session(session_id) is None:
            raise HTTPException(404, "session not found")
        return {"session_id": session_id, "capabilities": store.policy(session_id)}

    @router.put("/sessions/{session_id}/capabilities")
    async def update_policy(session_id: str, body: CapabilityUpdateBody) -> dict:
        session = session_store.get_session(session_id)
        if session is None:
            raise HTTPException(404, "session not found")
        if session["status"] in {"completed", "failed", "cancelled"}:
            raise HTTPException(409, "session is already terminal")
        try:
            updated = store.update(
                session_id,
                [item.model_dump(exclude_none=True) for item in body.capabilities],
            )
        except CapabilityValidationError as error:
            raise HTTPException(400, str(error)) from error
        return {"session_id": session_id, "capabilities": updated}

    return router
