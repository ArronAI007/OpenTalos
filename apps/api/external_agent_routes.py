"""External Agent probe and transactional config routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from agent_runtime.external_agents import (
    ADAPTERS,
    ConfigTransaction,
    ExternalAgentError,
    adapter,
    probe_version,
    version_at_least,
)


class ProbeBody(BaseModel):
    agent_id: str = Field(min_length=1)
    command: list[str] = Field(min_length=1)


class ConfigBody(BaseModel):
    path: str = Field(min_length=1)
    content: str


class RollbackBody(BaseModel):
    path: str = Field(min_length=1)
    backup_path: str = Field(min_length=1)


def create_external_agent_router() -> APIRouter:
    router = APIRouter(prefix="/api/external-agents", tags=["external-agents"])

    @router.get("/adapters")
    async def adapters() -> dict:
        return {"adapters": [dict(item) for item in ADAPTERS]}

    @router.post("/probe")
    async def probe(body: ProbeBody) -> dict:
        try:
            definition = adapter(body.agent_id)
            version = probe_version(body.command)
        except ExternalAgentError as error:
            raise HTTPException(400, str(error)) from error
        return {
            "agent_id": body.agent_id,
            "version": version,
            "minimum": definition["min_version"],
            "compatible": version_at_least(version, definition["min_version"]),
        }

    @router.post("/config/apply")
    async def apply_config(body: ConfigBody) -> dict:
        try:
            return ConfigTransaction(body.path).apply(body.content)
        except ExternalAgentError as error:
            raise HTTPException(400, str(error)) from error
        except OSError as error:
            raise HTTPException(400, str(error)) from error

    @router.post("/config/rollback")
    async def rollback_config(body: RollbackBody) -> dict:
        try:
            ConfigTransaction.restore(body.path, body.backup_path)
        except (ExternalAgentError, OSError) as error:
            raise HTTPException(400, str(error)) from error
        return {"restored": True, "path": body.path}

    return router
