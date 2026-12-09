"""HTTP contract for remote verl/AReaL training workers."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import quote

from domain import BackendCapability, BackendId


class RemoteBackendError(RuntimeError):
    pass


class RemoteTrainingBackend:
    def __init__(self, backend_id: BackendId) -> None:
        self.backend_id = backend_id
        env_name = (
            "AGENTRL_VERL_WORKER_URL"
            if backend_id == "verl"
            else "AGENTRL_AREAL_WORKER_URL"
        )
        token_name = (
            "AGENTRL_VERL_WORKER_TOKEN"
            if backend_id == "verl"
            else "AGENTRL_AREAL_WORKER_TOKEN"
        )
        self.worker_url = (os.environ.get(env_name) or "").rstrip("/") or None
        self.worker_token = os.environ.get(token_name) or None
        self.env_name = env_name
        labels = {
            "verl": "verl",
            "areal": "AReaL",
        }
        self.capability = BackendCapability(
            id=backend_id,
            name=labels[backend_id],
            available=self.worker_url is not None,
            reason=(
                None
                if self.worker_url
                else f"Set {env_name} to a remote training worker"
            ),
            capabilities=(
                ["grpo", "ppo", "remote_worker", "cancel", "artifacts"]
                if backend_id == "verl"
                else ["grpo", "async", "remote_worker", "cancel", "policy_lag"]
            ),
        )

    def submit(
        self,
        *,
        job_id: str,
        dataset_path: Path,
        manifest: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {
            **manifest,
            "job_id": job_id,
            "dataset_path": str(dataset_path),
        }
        return self._request("POST", "/jobs", payload)

    def status(self, external_id: str) -> dict[str, Any]:
        return self._request("GET", f"/jobs/{quote(external_id, safe='')}")

    def cancel(self, external_id: str) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/jobs/{quote(external_id, safe='')}/cancel",
            {},
        )

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self.worker_url:
            raise RemoteBackendError(f"{self.env_name} is not configured")
        body = (
            json.dumps(payload, ensure_ascii=False).encode("utf-8")
            if payload is not None
            else None
        )
        headers = {"Content-Type": "application/json"}
        if self.worker_token:
            headers["Authorization"] = f"Bearer {self.worker_token}"
        request = urllib.request.Request(
            self.worker_url + path,
            data=body,
            method=method,
            headers=headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                raw = response.read()
        except (OSError, urllib.error.URLError) as error:
            raise RemoteBackendError(str(error)) from error
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as error:
            raise RemoteBackendError("worker returned invalid JSON") from error
        if not isinstance(parsed, dict):
            raise RemoteBackendError("worker response must be a JSON object")
        return parsed
