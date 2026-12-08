"""HTTP sync clients against mock transports (015 T050)."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx

from sync_platform.clients import GitHubClient, S3Client, SyncClientError, WebDAVClient


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_webdav_put_get_head_and_missing() -> None:
    store: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        assert request.headers["authorization"].startswith("Basic ")
        if request.method == "PUT":
            store[name] = request.content
            return httpx.Response(201)
        if name not in store:
            return httpx.Response(404)
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-length": str(len(store[name]))})
        return httpx.Response(200, content=store[name])

    client = WebDAVClient("https://dav.example/backups", user="u", password="p", client=_client(handler))
    assert client.head("backup.bin") is None
    assert client.put("backup.bin", b"data") == {"size": 4}
    assert client.get("backup.bin") == b"data"
    assert client.head("backup.bin")["size"] == 4


def test_webdav_errors_raise() -> None:
    client = WebDAVClient(
        "https://dav.example", user="", password="",
        client=_client(lambda request: httpx.Response(401)),
    )
    try:
        client.put("x", b"1")
    except SyncClientError as error:
        assert error.status == 401
    else:  # pragma: no cover
        raise AssertionError("expected SyncClientError")


def test_s3_signs_requests_and_round_trips() -> None:
    store: dict[str, bytes] = {}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        auth = request.headers["authorization"]
        assert auth.startswith("AWS4-HMAC-SHA256 Credential=akid/")
        assert "x-amz-content-sha256" in request.headers
        name = request.url.path.rsplit("/", 1)[-1]
        if request.method == "PUT":
            store[name] = request.content
            return httpx.Response(200)
        if name not in store:
            return httpx.Response(404)
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-length": str(len(store[name]))})
        return httpx.Response(200, content=store[name])

    s3 = S3Client(
        endpoint="https://s3.example", region="us-east-1", bucket="b",
        prefix="opentalos/", access_key="akid", secret_key="secret",
        client=_client(handler),
    )
    assert s3.put("backup.bin", b"data")["size"] == 4
    assert s3.get("backup.bin") == b"data"
    assert s3.head("backup.bin")["size"] == 4
    assert s3.get("missing.bin") is None
    assert len(seen) == 4


def test_github_contents_round_trip() -> None:
    store: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.split("/contents/", 1)[1].split("/", 1)[-1]
        if request.method == "PUT":
            body = json.loads(request.content)
            store[name] = base64.b64decode(body["content"])
            return httpx.Response(201, json={"content": {"sha": "abc"}})
        if name not in store:
            return httpx.Response(404)
        content = base64.b64encode(store[name]).decode()
        return httpx.Response(200, json={"sha": "abc", "size": len(store[name]), "content": content})

    github = GitHubClient(
        "owner/repo", "backups", token="t",
        base_url="https://api.github.test", client=_client(handler),
    )
    assert github.put("backup.bin", b"data") == {"size": 4, "sha": "abc"}
    assert github.get("backup.bin") == b"data"
    assert github.head("backup.bin")["size"] == 4
    assert github.get("missing.bin") is None
