"""HTTP routes for the cross-Agent platform."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Query
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agent_platform.catalog import AgentCatalogError
from agent_platform.config import AgentConfigError
from agent_platform.secrets import AgentSecretError
from agent_platform.service import AgentNotFoundError, AgentPlatformService
from agent_platform.store import AgentPlatformValidationError


class BindingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    shortlist: list[str] = Field(default_factory=list)
    routing_preference: str | None = None


class ProfileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)


class LibraryItemBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    name: str = Field(min_length=1)
    content: str
    metadata: dict = Field(default_factory=dict)


class MoveLibraryItemBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    direction: Literal["up", "down"]


class ApplyLibraryItemBatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_ids: list[str] = Field(min_length=1)


class UpdateLibraryItemBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1)
    content: str | None = None
    metadata: dict | None = None


class LibraryItemBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    name: str = Field(min_length=1)
    content: str
    metadata: dict = Field(default_factory=dict)


def create_agent_platform_router(service: AgentPlatformService) -> APIRouter:
    router = APIRouter(prefix="/api/agent-platform", tags=["agent-platform"])

    @router.get("/catalog")
    async def catalog(
        installed_only: bool = False,
        q: str | None = None,
    ) -> dict:
        return {"agents": service.list_agents(installed_only=installed_only, query=q)}

    @router.post("/discover")
    async def discover() -> dict:
        return {"agents": await asyncio.to_thread(service.refresh_installations)}

    @router.get("/resources")
    async def resources() -> dict:
        return await asyncio.to_thread(service.list_resources)

    @router.get("/agents")
    async def agents(installed_only: bool = True) -> dict:
        return {"agents": service.list_agents(installed_only=installed_only)}

    @router.get("/agents/{agent_id}")
    async def agent(agent_id: str) -> dict:
        try:
            return service.get_agent(agent_id)
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error

    @router.get("/agents/{agent_id}/models")
    async def models(agent_id: str) -> dict:
        try:
            return {"models": service.model_options(agent_id)}
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error

    @router.patch("/agents/{agent_id}/binding")
    async def update_binding(agent_id: str, body: BindingBody) -> dict:
        try:
            return service.update_binding(
                agent_id,
                model=body.model,
                shortlist=body.shortlist,
                routing_preference=body.routing_preference,
            )
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error
        except AgentPlatformValidationError as error:
            raise HTTPException(400, str(error)) from error

    @router.delete("/agents/{agent_id}/binding", status_code=204)
    async def delete_binding(agent_id: str) -> None:
        try:
            service.clear_binding(agent_id)
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error

    @router.post("/agents/{agent_id}/configuration/preview")
    async def preview_configuration(agent_id: str) -> dict:
        try:
            return await asyncio.to_thread(service.preview_configuration, agent_id)
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error
        except AgentConfigError as error:
            raise HTTPException(400, str(error)) from error

    @router.post("/agents/{agent_id}/configuration/apply")
    async def apply_configuration(agent_id: str) -> dict:
        try:
            return await asyncio.to_thread(service.apply_configuration, agent_id)
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error
        except AgentConfigError as error:
            raise HTTPException(400, str(error)) from error

    @router.post("/agents/{agent_id}/restore")
    async def restore_configuration(agent_id: str) -> dict:
        try:
            return await asyncio.to_thread(service.restore_configuration, agent_id)
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error
        except AgentConfigError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/agents/{agent_id}/update-plan")
    async def update_plan(agent_id: str) -> dict:
        try:
            return service.update_plan(agent_id)
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error

    @router.post("/agents/{agent_id}/update")
    async def update_agent(agent_id: str, confirm: bool = Query(False)) -> dict:
        if not confirm:
            raise HTTPException(400, "explicit update confirmation is required")
        try:
            # execute_update 内部是 subprocess.run(timeout=300)，不能直接在事件循环里跑。
            return await asyncio.to_thread(service.execute_update, agent_id)
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error
        except AgentPlatformValidationError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/profiles")
    async def profiles() -> dict:
        return {"profiles": service.store.list_profiles()}

    @router.post("/profiles", status_code=201)
    async def save_profile(body: ProfileBody) -> dict:
        try:
            return service.save_profile(body.name)
        except AgentPlatformValidationError as error:
            raise HTTPException(400, str(error)) from error

    @router.post("/profiles/{profile_id}/apply")
    async def apply_profile(profile_id: str) -> dict:
        try:
            return service.apply_profile(profile_id)
        except AgentPlatformValidationError as error:
            raise HTTPException(404, str(error)) from error

    @router.delete("/profiles/{profile_id}", status_code=204)
    async def delete_profile(profile_id: str) -> None:
        if not service.store.delete_profile(profile_id):
            raise HTTPException(404, "profile not found")

    @router.get("/library")
    async def library(kind: str | None = None) -> dict:
        try:
            return {
                "items": service.store.list_library_items(
                    kind,
                    include_secret_content=False,
                )
            }
        except AgentSecretError as error:
            raise HTTPException(409, str(error)) from error

    @router.get("/library/{item_id}")
    async def library_item(item_id: str, reveal_secret: bool = False) -> dict:
        try:
            item = service.store.get_library_item(
                item_id,
                include_secret_content=reveal_secret,
            )
        except AgentSecretError as error:
            raise HTTPException(409, str(error)) from error
        if item is None:
            raise HTTPException(404, "library item not found")
        return item

    @router.post("/library/sync-all")
    async def sync_library() -> dict:
        return await asyncio.to_thread(service.sync_library)

    @router.get("/backups")
    async def backups() -> dict:
        return {"backups": await asyncio.to_thread(service.list_backups)}

    @router.get("/backups/export")
    async def export_backups() -> dict:
        return await asyncio.to_thread(service.export_backups)

    @router.post("/backups/import")
    async def import_backups(body: dict) -> dict:
        try:
            imported = await asyncio.to_thread(service.import_backups, body)
        except AgentPlatformValidationError as error:
            raise HTTPException(400, str(error)) from error
        return {"imported": imported}

    @router.post("/backups/{backup_id}/restore")
    async def restore_backup(backup_id: str) -> dict:
        try:
            return await asyncio.to_thread(service.restore_backup, backup_id)
        except AgentPlatformValidationError as error:
            raise HTTPException(404, str(error)) from error
        except AgentConfigError as error:
            raise HTTPException(400, str(error)) from error

    @router.post("/library", status_code=201)
    async def create_library_item(body: LibraryItemBody) -> dict:
        try:
            item = service.store.create_library_item(**body.model_dump())
            return service.store.get_library_item(
                item["id"], include_secret_content=False
            )
        except AgentPlatformValidationError as error:
            raise HTTPException(400, str(error)) from error
        except AgentSecretError as error:
            raise HTTPException(409, str(error)) from error

    @router.post("/library/{item_id}/move")
    async def move_library_item(item_id: str, body: MoveLibraryItemBody) -> dict:
        try:
            item = await asyncio.to_thread(
                service.store.move_library_item, item_id, body.direction
            )
        except AgentPlatformValidationError as error:
            raise HTTPException(400, str(error)) from error
        if item is None:
            raise HTTPException(404, "library item not found")
        return service.store.get_library_item(
            item_id, include_secret_content=False
        )

    @router.patch("/library/{item_id}")
    async def update_library_item(item_id: str, body: UpdateLibraryItemBody) -> dict:
        try:
            updated = service.store.update_library_item(
                item_id,
                name=body.name,
                content=body.content,
                metadata=body.metadata,
            )
        except AgentPlatformValidationError as error:
            raise HTTPException(400, str(error)) from error
        except AgentSecretError as error:
            raise HTTPException(409, str(error)) from error
        if updated is None:
            raise HTTPException(404, "library item not found")
        return service.store.get_library_item(
            item_id, include_secret_content=False
        )

    @router.delete("/library/{item_id}", status_code=204)
    async def delete_library_item(item_id: str) -> None:
        try:
            deleted = service.delete_library_item(item_id)
        except AgentConfigError as error:
            raise HTTPException(400, str(error)) from error
        if not deleted:
            raise HTTPException(404, "library item not found")

    @router.post("/agents/{agent_id}/library/{item_id}/apply")
    async def apply_library_item(agent_id: str, item_id: str) -> dict:
        try:
            return await asyncio.to_thread(service.apply_library_item, agent_id, item_id)
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error
        except AgentConfigError as error:
            raise HTTPException(400, str(error)) from error
        except AgentPlatformValidationError as error:
            raise HTTPException(404, str(error)) from error

    @router.post("/library/{item_id}/apply-batch")
    async def apply_library_item_batch(
        item_id: str, body: ApplyLibraryItemBatchBody
    ) -> dict:
        try:
            return await asyncio.to_thread(
                service.apply_library_item_to_agents,
                item_id,
                body.agent_ids,
            )
        except AgentPlatformValidationError as error:
            raise HTTPException(404, str(error)) from error

    @router.delete("/agents/{agent_id}/library/{item_id}", status_code=200)
    async def remove_library_item(agent_id: str, item_id: str) -> dict:
        try:
            return await asyncio.to_thread(service.remove_library_item, agent_id, item_id)
        except AgentNotFoundError as error:
            raise HTTPException(404, "Agent not found") from error
        except AgentConfigError as error:
            raise HTTPException(400, str(error)) from error

    return router


__all__ = ["AgentCatalogError", "create_agent_platform_router"]
