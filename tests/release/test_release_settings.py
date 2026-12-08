"""Update settings drive source, auto-check and proxy (015 T048)."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient

import apps.api.release_routes as release_routes
from apps.api.release_routes import create_release_router
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore
from release_platform.updater import canonical_manifest_payload


def _setup(tmp_path: Path):
    private_key = Ed25519PrivateKey.generate()
    artifact = b"pkg"
    manifest = {
        "schema": 1, "channel": "stable", "version": "1.1.0", "platform": "darwin",
        "arch": "x86_64", "minimum_version": "1.0.0",
        "url": "https://updates.example/OpenTalos.dmg",
        "sha256": hashlib.sha256(artifact).hexdigest(), "size": len(artifact),
        "published_at": "2026-11-16T00:00:00Z",
    }
    manifest["signature"] = base64.b64encode(
        private_key.sign(canonical_manifest_payload(manifest))
    ).decode()
    resources = tmp_path / "res"
    key_path = resources / "runtime" / "update-public-key.pem"
    key_path.parent.mkdir(parents=True)
    key_path.write_bytes(private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ))
    return resources, manifest


def test_mirror_source_and_auto_check_off(tmp_path, monkeypatch) -> None:
    resources, manifest = _setup(tmp_path)
    store = ControlPlaneStore(tmp_path / "chat.db")
    AppSettingsStore(store).update(
        {"update_source": "mirror", "update_source_url": "https://mirror.example/updates",
         "auto_check_updates": False}
    )
    seen: list[str] = []

    def fetch(url: str) -> bytes:
        seen.append(url)
        return json.dumps(manifest).encode()

    app = FastAPI()
    app.include_router(create_release_router(
        data_dir=tmp_path / "data", resources=resources, version="1.0.0",
        platform_name="darwin", arch="x86_64", environ={}, fetcher=fetch,
        settings_store=store,
    ))
    client = TestClient(app)
    skipped = client.post("/api/release/update/check")
    assert skipped.json()["skipped"] == "auto updates disabled"
    assert seen == []
    manual = client.post("/api/release/update/check?manual=true")
    assert manual.json()["available"] is True
    assert seen[0] == "https://mirror.example/updates/OpenTalos-update-darwin-x86_64.json"


def test_update_proxy_is_used_for_downloads(tmp_path, monkeypatch) -> None:
    resources, manifest = _setup(tmp_path)
    store = ControlPlaneStore(tmp_path / "chat.db")
    AppSettingsStore(store).update({"update_proxy": "http://update:9090"})
    seen: list[str | None] = []
    monkeypatch.setattr(
        release_routes, "_http_fetch",
        lambda url, proxy=None: (seen.append(proxy), json.dumps(manifest).encode())[1],
    )
    app = FastAPI()
    app.include_router(create_release_router(
        data_dir=tmp_path / "data", resources=resources, version="1.0.0",
        platform_name="darwin", arch="x86_64", environ={}, settings_store=store,
    ))
    TestClient(app).post("/api/release/update/check?manual=true")
    assert seen == ["http://update:9090"]
