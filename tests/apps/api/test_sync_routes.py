"""Sync API status codes and payloads (015 T052)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.api.sync_routes import create_sync_router
from sync_platform.service import SyncError


class StubService:
    def __init__(self) -> None:
        self.uploads: list[dict] = []
        self.downloads: list[dict] = []

    class Runs:
        @staticmethod
        def recent_runs(limit: int = 20):
            return [{"id": 1, "provider": "webdav", "status": "ok"}]

    def __init_runs(self):
        pass

    runs = Runs()

    def status(self) -> dict:
        return {"provider": "webdav", "configured": True}

    def upload(self, files, *, force=None, passphrase=None):
        self.uploads.append({"files": files, "force": force})
        if force == "boom":
            raise SyncError("conflict", "remote differs", payload={"remote": {"version": "v2"}})
        if force == "nopass":
            raise SyncError("passphrase_required", "need passphrase")
        return {"ok": True, "version": "v1", "bytes": 1, "attempts": 1}

    def download(self, *, version=None, apply=None, passphrase=None):
        self.downloads.append({"version": version})
        return {"ok": True, "version": version or "v1", "files": 1, "restored": apply({"settings.json": b"{}"}) if apply else []}

    def test_connection(self):
        return {"ok": True, "latency_ms": 5}


def _client() -> tuple[TestClient, StubService]:
    service = StubService()
    app = FastAPI()
    app.include_router(
        create_sync_router(
            service,
            collect=lambda: {"settings.json": b"{}"},
            apply_files=lambda files: ["settings"],
        )
    )
    return TestClient(app), service


def test_status_and_upload_flow() -> None:
    client, service = _client()
    assert client.get("/api/sync/status").json()["provider"] == "webdav"
    response = client.post("/api/sync/upload", json={})
    assert response.status_code == 200
    assert service.uploads[0]["files"] == {"settings.json": b"{}"}


def test_conflict_maps_to_409_with_payload() -> None:
    client, _ = _client()
    response = client.post("/api/sync/upload", json={"force": "boom"})
    assert response.status_code == 409
    assert response.json()["detail"]["remote"]["version"] == "v2"


def test_missing_passphrase_is_400() -> None:
    client, _ = _client()
    assert client.post("/api/sync/upload", json={"force": "nopass"}).status_code == 400


def test_download_and_restore_apply_files() -> None:
    client, service = _client()
    response = client.post("/api/sync/download", json={"version": "v9"})
    assert response.status_code == 200
    assert response.json()["restored"] == ["settings"]
    assert client.post("/api/sync/restore", json={"version": "v9"}).status_code == 200
    assert [item["version"] for item in service.downloads] == ["v9", "v9"]


def test_runs_and_provider_test() -> None:
    client, _ = _client()
    assert client.get("/api/sync/runs?limit=5").json()["runs"][0]["status"] == "ok"
    assert client.post("/api/sync/providers/test").json()["ok"] is True
