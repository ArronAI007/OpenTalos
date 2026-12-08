"""Proxy test endpoint honours kind and named proxies (015 T047)."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import settings_routes
from model_platform.control_plane import ControlPlaneStore


class FakeClient:
    seen: list[dict] = []

    def __init__(self, **kwargs) -> None:
        FakeClient.seen.append(kwargs)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url: str):
        return httpx.Response(200, request=httpx.Request("GET", url))


def _client(tmp_path) -> TestClient:
    store = ControlPlaneStore(tmp_path / "chat.db")
    app = FastAPI()
    app.include_router(settings_routes.create_settings_router(store))
    return TestClient(app)


def test_proxy_test_uses_update_proxy(tmp_path, monkeypatch) -> None:
    FakeClient.seen.clear()
    monkeypatch.setattr(settings_routes.httpx, "AsyncClient", FakeClient)
    client = _client(tmp_path)
    client.patch(
        "/api/settings",
        json={"settings": {"proxy": "http://global:1", "update_proxy": "http://update:2"}},
    )
    response = client.post(
        "/api/settings/proxy-test",
        json={"kind": "update", "url": "https://example.com"},
    )
    assert response.status_code == 200
    assert FakeClient.seen[-1]["proxy"] == "http://update:2"


def test_proxy_test_uses_named_proxy(tmp_path, monkeypatch) -> None:
    FakeClient.seen.clear()
    monkeypatch.setattr(settings_routes.httpx, "AsyncClient", FakeClient)
    client = _client(tmp_path)
    client.patch(
        "/api/settings",
        json={
            "settings": {
                "proxy": "http://global:1",
                "named_proxies": json.dumps([{"name": "work", "url": "socks5://127.0.0.1:1080"}]),
                "active_named_proxy": "work",
            }
        },
    )
    client.post("/api/settings/proxy-test", json={"kind": "global", "url": "https://example.com"})
    assert FakeClient.seen[-1]["proxy"] == "socks5://127.0.0.1:1080"


def test_plugin_kind_is_rejected(tmp_path) -> None:
    response = _client(tmp_path).post(
        "/api/settings/proxy-test", json={"kind": "plugin", "url": "https://example.com"}
    )
    assert response.status_code == 422 or response.status_code == 400
