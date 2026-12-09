"""HTTP adapter for an AgentRL evaluation worker."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import quote

from domain import EvaluationCapability


class RemoteEvaluationError(RuntimeError):
    pass


class RemoteEvaluationWorker:
    def __init__(self) -> None:
        self.worker_url = (
            os.environ.get("AGENTRL_EVAL_WORKER_URL") or ""
        ).rstrip("/") or None
        self.worker_token = os.environ.get("AGENTRL_EVAL_WORKER_TOKEN") or None
        self.capability = EvaluationCapability(
            available=self.worker_url is not None,
            reason=(
                None
                if self.worker_url
                else "Set AGENTRL_EVAL_WORKER_URL to an evaluation worker"
            ),
            capabilities=[
                "before_after",
                "same_harness",
                "pass_rate",
                "case_results",
                "cancel",
            ],
        )

    def submit(
        self,
        *,
        evaluation_id: str,
        dataset_path: Path,
        dataset_digest: str,
        manifest: dict[str, Any],
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/evals",
            {
                **manifest,
                "evaluation_id": evaluation_id,
                "dataset_path": str(dataset_path),
                "dataset_digest": dataset_digest,
            },
        )

    def status(self, external_id: str) -> dict[str, Any]:
        return self._request("GET", f"/evals/{quote(external_id, safe='')}")

    def cancel(self, external_id: str) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/evals/{quote(external_id, safe='')}/cancel",
            {},
        )

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self.worker_url:
            raise RemoteEvaluationError("AGENTRL_EVAL_WORKER_URL is not configured")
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
            raise RemoteEvaluationError(str(error)) from error
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as error:
            raise RemoteEvaluationError(
                "evaluation worker returned invalid JSON"
            ) from error
        if not isinstance(parsed, dict):
            raise RemoteEvaluationError(
                "evaluation worker response must be a JSON object"
            )
        return parsed
