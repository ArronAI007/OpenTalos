"""Remote sync clients: WebDAV, S3 (SigV4), GitHub contents (015 T056).

All clients expose `put/get/head` and raise `SyncClientError` for HTTP failures;
`get`/`head` return None for a missing object.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote, urlparse

import httpx


class SyncClientError(RuntimeError):
    def __init__(self, status: int | None, message: str) -> None:
        super().__init__(message)
        self.status = status


class SyncClient(Protocol):
    def put(self, name: str, data: bytes) -> dict: ...
    def get(self, name: str) -> bytes | None: ...
    def head(self, name: str) -> dict | None: ...


def _fail(response: httpx.Response) -> None:
    if response.status_code >= 400:
        raise SyncClientError(response.status_code, f"{response.status_code} {response.reason_phrase}")


class WebDAVClient:
    def __init__(
        self, base_url: str, *, user: str, password: str, client: httpx.Client | None = None
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth = (user, password) if user else None
        self._client = client or httpx.Client(timeout=60, follow_redirects=True)
        self._owns = client is None

    def _url(self, name: str) -> str:
        return f"{self.base_url}/{quote(name)}"

    def put(self, name: str, data: bytes) -> dict:
        response = self._client.put(self._url(name), content=data, auth=self.auth)
        _fail(response)
        return {"size": len(data)}

    def get(self, name: str) -> bytes | None:
        response = self._client.get(self._url(name), auth=self.auth)
        if response.status_code == 404:
            return None
        _fail(response)
        return response.content

    def head(self, name: str) -> dict | None:
        response = self._client.head(self._url(name), auth=self.auth)
        if response.status_code == 404:
            return None
        _fail(response)
        return {
            "size": int(response.headers.get("content-length") or 0),
            "etag": response.headers.get("etag", "").strip('"'),
        }

    def close(self) -> None:
        if self._owns:
            self._client.close()


@dataclass(frozen=True)
class S3Client:
    endpoint: str
    region: str
    bucket: str
    prefix: str
    access_key: str
    secret_key: str
    client: httpx.Client | None = None

    @property
    def _http(self) -> httpx.Client:
        return self.client or httpx.Client(timeout=60)

    def _url(self, name: str) -> str:
        return f"{self.endpoint.rstrip('/')}/{self.bucket}/{self.prefix}{quote(name)}"

    def _headers(self, method: str, url: str, payload: bytes) -> dict[str, str]:
        now = datetime.datetime.now(datetime.UTC)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        day = amz_date[:8]
        parsed = urlparse(url)
        payload_hash = hashlib.sha256(payload).hexdigest()
        headers = {
            "host": parsed.netloc,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        }
        signed = ";".join(sorted(headers))
        canonical_headers = "".join(f"{key}:{headers[key]}\n" for key in sorted(headers))
        canonical = (
            f"{method}\n{parsed.path or '/'}\n\n{canonical_headers}\n{signed}\n{payload_hash}"
        )
        scope = f"{day}/{self.region}/s3/aws4_request"
        to_sign = (
            "AWS4-HMAC-SHA256\n" + amz_date + "\n" + scope + "\n"
            + hashlib.sha256(canonical.encode()).hexdigest()
        )

        def sign(key: bytes, message: str) -> bytes:
            return hmac.new(key, message.encode(), hashlib.sha256).digest()

        k_date = sign(("AWS4" + self.secret_key).encode(), day)
        signing_key = sign(sign(sign(k_date, self.region), "s3"), "aws4_request")
        signature = hmac.new(signing_key, to_sign.encode(), hashlib.sha256).hexdigest()
        headers["authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key}/{scope},"
            f" SignedHeaders={signed}, Signature={signature}"
        )
        return headers

    def put(self, name: str, data: bytes) -> dict:
        url = self._url(name)
        response = self._http.put(url, content=data, headers=self._headers("PUT", url, data))
        _fail(response)
        return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    def get(self, name: str) -> bytes | None:
        url = self._url(name)
        response = self._http.get(url, headers=self._headers("GET", url, b""))
        if response.status_code == 404:
            return None
        _fail(response)
        return response.content

    def head(self, name: str) -> dict | None:
        url = self._url(name)
        response = self._http.head(url, headers=self._headers("HEAD", url, b""))
        if response.status_code == 404:
            return None
        _fail(response)
        return {"size": int(response.headers.get("content-length") or 0)}


class GitHubClient:
    def __init__(
        self,
        repo: str,
        path: str,
        *,
        token: str,
        base_url: str = "https://api.github.com",
        client: httpx.Client | None = None,
    ) -> None:
        self.repo = repo
        self.path = path.strip("/")
        self.token = token
        self.base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=60)
        self._owns = client is None

    def _url(self, name: str) -> str:
        return f"{self.base_url}/repos/{self.repo}/contents/{quote(f'{self.path}/{name}'.strip('/'))}"

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"}

    def _meta(self, name: str) -> dict | None:
        response = self._client.get(self._url(name), headers=self._headers)
        if response.status_code == 404:
            return None
        _fail(response)
        payload = response.json()
        return {"sha": payload.get("sha"), "size": payload.get("size", 0), "content": payload}

    def put(self, name: str, data: bytes) -> dict:
        existing = self._meta(name)
        body = {
            "message": f"opentalos backup {name}",
            "content": base64.b64encode(data).decode(),
        }
        if existing and existing.get("sha"):
            body["sha"] = existing["sha"]
        response = self._client.put(self._url(name), headers=self._headers, json=body)
        _fail(response)
        payload = response.json()
        return {"size": len(data), "sha": payload.get("content", {}).get("sha")}

    def get(self, name: str) -> bytes | None:
        meta = self._meta(name)
        if meta is None:
            return None
        content = meta["content"].get("content") or ""
        return base64.b64decode(content.replace("\n", ""))

    def head(self, name: str) -> dict | None:
        meta = self._meta(name)
        if meta is None:
            return None
        return {"size": meta["size"], "sha256": meta.get("sha")}

    def close(self) -> None:
        if self._owns:
            self._client.close()
