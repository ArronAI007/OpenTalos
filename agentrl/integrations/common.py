"""Shared episode conversion and reporting for native SDK bridges."""

from __future__ import annotations

import dataclasses
import json
import math
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from domain import Episode, RewardSignal, TraceStep


def env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else default


def json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    if dataclasses.is_dataclass(value):
        return json_safe(dataclasses.asdict(value))
    if hasattr(value, "model_dump"):
        try:
            return json_safe(value.model_dump(mode="json"))
        except TypeError:
            return json_safe(value.model_dump())
    if hasattr(value, "to_dict"):
        return json_safe(value.to_dict())
    return str(value)


def finite_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def token_ids(value: Any) -> list[int]:
    if not isinstance(value, list):
        return []
    result: list[int] = []
    for item in value:
        try:
            result.append(int(item))
        except (TypeError, ValueError):
            return []
    return result


def task_identity(value: Any, fallback: str) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, dict):
        for key in ("task_id", "id", "instance_id", "data_id", "name"):
            candidate = value.get(key)
            if candidate is not None and str(candidate).strip():
                return str(candidate).strip()
        metadata = value.get("metadata")
        if isinstance(metadata, dict):
            for key in ("task_id", "id", "instance_id", "data_id"):
                candidate = metadata.get(key)
                if candidate is not None and str(candidate).strip():
                    return str(candidate).strip()
    for key in ("id", "task_id"):
        candidate = getattr(value, key, None)
        if candidate is not None and str(candidate).strip():
            return str(candidate).strip()
    return fallback


@dataclass(frozen=True)
class ReporterConfig:
    episode_endpoint: str
    agent_id: str | None
    timeout_seconds: float = 30.0
    token: str | None = None
    fail_open: bool = True

    @classmethod
    def from_env(cls) -> "ReporterConfig":
        endpoint = env("AGENTRL_EPISODE_ENDPOINT")
        if not endpoint:
            capture_run_id = env("AGENTRL_CAPTURE_RUN_ID")
            control_plane_url = env(
                "AGENTRL_CONTROL_PLANE_URL", "http://127.0.0.1:8420"
            )
            if not capture_run_id:
                raise ValueError(
                    "set AGENTRL_EPISODE_ENDPOINT or both "
                    "AGENTRL_CAPTURE_RUN_ID and AGENTRL_CONTROL_PLANE_URL"
                )
            endpoint = (
                f"{control_plane_url.rstrip('/')}/capture-runs/"
                f"{capture_run_id}/episodes"
            )
        return cls(
            episode_endpoint=endpoint,
            agent_id=env("AGENTRL_AGENT_ID"),
            timeout_seconds=float(env("AGENTRL_REPORT_TIMEOUT_SECONDS") or "30"),
            token=env("AGENTRL_CONTROL_PLANE_TOKEN"),
            fail_open=env("AGENTRL_REPORT_FAIL_OPEN", "1") != "0",
        )


class EpisodeReporter:
    def __init__(self, config: ReporterConfig) -> None:
        self.config = config

    def report(self, episodes: Iterable[Episode]) -> dict[str, Any]:
        payload = [episode.model_dump(mode="json") for episode in episodes]
        if not payload:
            return {"accepted": 0}
        try:
            result = self._post({"episodes": payload})
        except (OSError, ValueError, urllib.error.URLError) as error:
            if not self.config.fail_open:
                raise
            return {
                "accepted": 0,
                "error": str(error),
                "failed_episode_ids": [item["id"] for item in payload],
            }
        return result

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self.config.token:
            headers["Authorization"] = f"Bearer {self.config.token}"
        request = urllib.request.Request(
            self.config.episode_endpoint,
            data=json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8"),
            method="POST",
            headers=headers,
        )
        with urllib.request.urlopen(
            request, timeout=self.config.timeout_seconds
        ) as response:
            raw = response.read()
        if not raw:
            return {}
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("episode ingestion response must be a JSON object")
        return parsed


def make_episode(
    *,
    task_id: str,
    agent_id: str | None,
    model_id: str | None,
    status: str,
    steps: list[TraceStep],
    rewards: list[RewardSignal],
    final_reward: float,
    metadata: dict[str, Any],
) -> Episode:
    return Episode(
        task_id=task_id,
        agent_id=agent_id,
        model_id=model_id,
        status=status,  # type: ignore[arg-type]
        steps=steps,
        rewards=rewards,
        final_reward=final_reward,
        metadata=metadata,
    )
