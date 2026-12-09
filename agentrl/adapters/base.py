"""Stable adapter interfaces used by the AgentRL control plane."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from domain import HarnessCapability, BackendCapability


class HarnessAdapter(Protocol):
    capability: HarnessCapability

    def capture_manifest(
        self,
        *,
        capture_run_id: str,
        control_plane_url: str,
        request: dict[str, Any],
    ) -> dict[str, Any]: ...


class BackendAdapter(Protocol):
    capability: BackendCapability

    def submit(
        self,
        *,
        job_id: str,
        dataset_path: Path,
        manifest: dict[str, Any],
    ) -> dict[str, Any]: ...

    def status(self, external_id: str) -> dict[str, Any]: ...

    def cancel(self, external_id: str) -> dict[str, Any]: ...
