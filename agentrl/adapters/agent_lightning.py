"""Agent Lightning harness configuration without importing its GPU dependencies."""

from __future__ import annotations

import os
from typing import Any

from domain import HarnessCapability


class AgentLightningAdapter:
    capability = HarnessCapability(
        id="agent_lightning",
        name="Agent Lightning",
        available=True,
        capabilities=[
            "transparent_proxy",
            "existing_harness",
            "local_rollout",
            "kubernetes_rollout",
        ],
    )

    def capture_manifest(
        self,
        *,
        capture_run_id: str,
        control_plane_url: str,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        episode_endpoint = (
            f"{control_plane_url.rstrip('/')}/capture-runs/{capture_run_id}/episodes"
        )
        complete_endpoint = (
            f"{control_plane_url.rstrip('/')}/capture-runs/{capture_run_id}/complete"
        )
        proxy_url = (
            os.environ.get("AGENTRL_CAPTURE_PROXY_URL") or ""
        ).rstrip("/") or None
        proxy_command = (
            f"AGENTRL_CAPTURE_RUN_ID={capture_run_id} "
            f"AGENTRL_CONTROL_PLANE_URL={control_plane_url.rstrip('/')} "
            f"AGENTRL_UPSTREAM_BASE_URL={request.get('upstream_base_url') or '<model-api>/v1'} "
            "python -m capture_proxy"
        )
        return {
            "adapter": "agent_lightning",
            "capture_run_id": capture_run_id,
            "episode_endpoint": episode_endpoint,
            "complete_endpoint": complete_endpoint,
            "upstream_base_url": request.get("upstream_base_url"),
            "agent_id": request.get("agent_id"),
            "proxy": {
                "base_url": proxy_url,
                "openai_base_url": f"{proxy_url}/v1" if proxy_url else None,
                "finish_endpoint": (
                    f"{proxy_url}/agentrl/sessions/finish" if proxy_url else None
                ),
                "start_command": proxy_command,
                "tracking_headers": {
                    "session": "X-AgentRL-Session-ID",
                    "task": "X-AgentRL-Task-ID",
                    "agent": "X-AgentRL-Agent-ID",
                    "step": "X-AgentRL-Step-Index",
                    "promptTokenIds": "X-AgentRL-Prompt-Token-IDs",
                    "toolName": "X-AgentRL-Tool-Name",
                    "toolArguments": "X-AgentRL-Tool-Arguments",
                    "observation": "X-AgentRL-Observation",
                },
            },
            "environment": {
                "AGENTRL_CAPTURE_RUN_ID": capture_run_id,
                "AGENTRL_EPISODE_ENDPOINT": episode_endpoint,
                "AGENTRL_COMPLETE_ENDPOINT": complete_endpoint,
                "AGENTRL_CAPTURE_PROXY_URL": proxy_url,
            },
        }


class RLLMHarnessAdapter:
    capability = HarnessCapability(
        id="rllm",
        name="rLLM",
        available=False,
        reason="rLLM Harness adapter is scheduled for the next milestone",
        capabilities=["sdk_rollout", "cli_harness", "benchmarks"],
    )

    def capture_manifest(
        self,
        *,
        capture_run_id: str,
        control_plane_url: str,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "adapter": "rllm",
            "capture_run_id": capture_run_id,
            "control_plane_url": control_plane_url,
            "request": request,
        }
