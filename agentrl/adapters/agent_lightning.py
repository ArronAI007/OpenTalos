"""Agent Lightning harness configuration without importing its GPU dependencies."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
from pathlib import Path
from typing import Any

from domain import HarnessCapability


_INTEGRATIONS_DIR = Path(__file__).resolve().parents[1] / "integrations"


def _installed(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


class AgentLightningAdapter:
    def __init__(self, *, native_available: bool | None = None) -> None:
        self.native_available = (
            (
                _installed("agentlightning")
                or os.environ.get("AGENTRL_AGENTLIGHTNING_NATIVE") == "1"
            )
            if native_available is None
            else native_available
        )
        capabilities = [
            "transparent_proxy",
            "existing_harness",
            "local_rollout",
            "kubernetes_rollout",
            "event_ingestion",
        ]
        if self.native_available:
            capabilities.insert(0, "native_sdk")
        self.capability = HarnessCapability(
            id="agent_lightning",
            name="Agent Lightning",
            available=True,
            reason=(
                None
                if self.native_available
                else "Install the agent-lightning extra for native RolloutHooks"
            ),
            capabilities=capabilities,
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
        dynamic_proxy = (
            os.environ.get("AGENTRL_DYNAMIC_CAPTURE_PROXY", "").strip() == "1"
        )
        run_proxy_url = (
            f"{proxy_url}/capture-runs/{capture_run_id}"
            if proxy_url and dynamic_proxy
            else proxy_url
        )
        proxy_command = (
            f"AGENTRL_CAPTURE_RUN_ID={capture_run_id} "
            f"AGENTRL_CONTROL_PLANE_URL={control_plane_url.rstrip('/')} "
            f"AGENTRL_UPSTREAM_BASE_URL={request.get('upstream_base_url') or '<model-api>/v1'} "
            "python -m capture_proxy"
        )
        native_hook = _INTEGRATIONS_DIR / "agentlightning_hooks.py"
        native_server = (
            os.environ.get("AGENTRL_AGENTLIGHTNING_SERVER_URL") or ""
        ).rstrip("/") or None
        return {
            "adapter": "agent_lightning",
            "capture_run_id": capture_run_id,
            "episode_endpoint": episode_endpoint,
            "complete_endpoint": complete_endpoint,
            "upstream_base_url": request.get("upstream_base_url"),
            "agent_id": request.get("agent_id"),
            "proxy": {
                "base_url": proxy_url,
                "dynamic": dynamic_proxy,
                "openai_base_url": (
                    f"{run_proxy_url}/v1" if run_proxy_url else None
                ),
                "finish_endpoint": (
                    f"{run_proxy_url}/agentrl/sessions/finish"
                    if run_proxy_url
                    else None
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
            "native": {
                "available": self.native_available,
                "package_version": _version("agentlightning"),
                "server_url": native_server,
                "hook_path": str(native_hook),
                "trainer_config": {
                    "agentlightning.hooks": str(native_hook),
                    "agentlightning.agl_base_url": native_server,
                },
                "environment": {
                    "AGENTRL_EPISODE_ENDPOINT": episode_endpoint,
                    "AGENTRL_CAPTURE_RUN_ID": capture_run_id,
                    "AGENTRL_CONTROL_PLANE_URL": control_plane_url.rstrip("/"),
                    "AGENTRL_AGENT_ID": request.get("agent_id"),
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
    def __init__(self, *, native_available: bool | None = None) -> None:
        self.native_available = (
            (
                _installed("rllm")
                or os.environ.get("AGENTRL_RLLM_NATIVE") == "1"
            )
            if native_available is None
            else native_available
        )
        self.capability = HarnessCapability(
            id="rllm",
            name="rLLM",
            available=self.native_available,
            reason=(
                None
                if self.native_available
                else "Install the rLLM SDK and add AgentRL to PYTHONPATH"
            ),
            capabilities=[
                "native_sdk",
                "agent_flow",
                "sdk_rollout",
                "cli_harness",
                "benchmarks",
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
        return {
            "adapter": "rllm",
            "capture_run_id": capture_run_id,
            "control_plane_url": control_plane_url,
            "episode_endpoint": episode_endpoint,
            "native": {
                "available": self.native_available,
                "package_version": _version("rllm"),
                "bridge_path": str(_INTEGRATIONS_DIR / "rllm_bridge.py"),
                "wrapper_class": "OpenTalosRLLMFlow",
                "usage": (
                    "from integrations.rllm_bridge import OpenTalosRLLMFlow; "
                    "agent_flow = OpenTalosRLLMFlow(agent_flow)"
                ),
                "environment": {
                    "AGENTRL_EPISODE_ENDPOINT": episode_endpoint,
                    "AGENTRL_AGENT_ID": request.get("agent_id"),
                },
            },
            "request": request,
        }
