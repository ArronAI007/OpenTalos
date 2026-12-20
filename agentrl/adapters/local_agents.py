"""Harness adapters for importing local OpenTalos and external Agent traces."""

from __future__ import annotations

from typing import Any

from domain import HarnessCapability


class OpenTalosHarnessAdapter:
    """Reads OpenTalos local task/messages history through the local API."""

    def __init__(self) -> None:
        self.capability = HarnessCapability(
            id="opentalos",
            name="OpenTalos",
            available=True,
            reason=None,
            capabilities=["local_trace_import", "tool_calls", "existing_harness"],
        )

    def capture_manifest(
        self,
        *,
        capture_run_id: str,
        control_plane_url: str,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "adapter": "opentalos",
            "mode": "local_import",
            "capture_run_id": capture_run_id,
            "control_plane_url": control_plane_url,
            "source": "OpenTalos 本地会话与工具调用记录",
            "endpoint": (
                f"{control_plane_url.rstrip('/')}/capture-runs/{capture_run_id}/episodes"
            ),
            "complete_endpoint": (
                f"{control_plane_url.rstrip('/')}/capture-runs/{capture_run_id}/complete"
            ),
        }


class ExternalAgentHarnessAdapter:
    """Imports local external coding-Agent histories (Pi/Codex/Claude/DSH)."""

    def __init__(self) -> None:
        self.capability = HarnessCapability(
            id="external",
            name="外部 Agent",
            available=True,
            reason=None,
            capabilities=["local_sessions", "tool_calls", "existing_harness"],
        )

    def capture_manifest(
        self,
        *,
        capture_run_id: str,
        control_plane_url: str,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "adapter": "external",
            "mode": "local_import",
            "capture_run_id": capture_run_id,
            "control_plane_url": control_plane_url,
            "source": "Pi / Codex / Claude Code / DSH / WorkBuddy 本地会话",
            "endpoint": (
                f"{control_plane_url.rstrip('/')}/capture-runs/{capture_run_id}/episodes"
            ),
            "complete_endpoint": (
                f"{control_plane_url.rstrip('/')}/capture-runs/{capture_run_id}/complete"
            ),
        }
