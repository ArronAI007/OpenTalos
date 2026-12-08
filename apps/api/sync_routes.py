"""Sync HTTP API (015 T058): status, upload, download, restore, runs."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from sync_platform.service import SyncError, SyncService

_STATUS = {
    "sync_not_configured": 400,
    "passphrase_required": 400,
    "unsafe_backup": 400,
    "sync_unauthorized": 401,
    "sync_busy": 409,
    "conflict": 409,
    "sync_corrupt": 422,
    "sync_unreachable": 502,
}


class UploadBody(BaseModel):
    force: str | None = None
    passphrase: str | None = None


class DownloadBody(BaseModel):
    version: str | None = None
    apply: bool = True
    passphrase: str | None = None


class RestoreBody(BaseModel):
    version: str | None = None


def create_sync_router(
    service: SyncService,
    *,
    collect: Callable[[], dict[str, bytes]],
    apply_files: Callable[[dict[str, bytes]], list[str]],
) -> APIRouter:
    router = APIRouter(prefix="/api/sync", tags=["sync"])
    lock = asyncio.Lock()

    def fail(error: SyncError) -> HTTPException:
        detail: Any = str(error)
        if error.payload:
            detail = {"message": str(error), **error.payload}
        return HTTPException(_STATUS.get(error.code, 500), detail)

    @router.get("/status")
    async def status() -> dict:
        return service.status()

    @router.post("/upload")
    async def upload(body: UploadBody) -> dict:
        if lock.locked():
            raise HTTPException(409, "sync_busy")
        async with lock:
            try:
                return await asyncio.to_thread(
                    service.upload, collect(), force=body.force, passphrase=body.passphrase
                )
            except SyncError as error:
                raise fail(error) from error

    @router.post("/download")
    async def download(body: DownloadBody) -> dict:
        if lock.locked():
            raise HTTPException(409, "sync_busy")
        async with lock:
            try:
                return await asyncio.to_thread(
                    service.download,
                    version=body.version,
                    apply=apply_files if body.apply else None,
                    passphrase=body.passphrase,
                )
            except SyncError as error:
                raise fail(error) from error

    @router.post("/restore")
    async def restore(body: RestoreBody) -> dict:
        return await download(DownloadBody(version=body.version, apply=True))

    @router.get("/runs")
    async def runs(limit: int = 20) -> dict:
        return {"runs": service.runs.recent_runs(limit=max(1, min(limit, 100)))}

    @router.post("/providers/test")
    async def test_provider() -> dict:
        try:
            return await asyncio.to_thread(service.test_connection)
        except SyncError as error:
            raise fail(error) from error

    return router


def default_paths(data_dir: Path) -> tuple[Path, Path]:
    """Convenience for wiring: plugin store root and pre-restore dir."""
    return data_dir / "plugins", data_dir / "backups"
