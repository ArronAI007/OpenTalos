"""Canonical AgentRL contracts shared by harness and training adapters."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


HarnessId = Literal["agent_lightning", "rllm", "opentalos", "external"]
BackendId = Literal["verl", "areal"]
JobStatus = Literal[
    "queued",
    "running",
    "completed",
    "failed",
    "cancelled",
]
EvaluationStatus = Literal[
    "queued",
    "running",
    "completed",
    "failed",
    "cancelled",
]
ReleaseStatus = Literal["candidate", "approved", "released", "rejected"]


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TraceStep(BaseModel):
    index: int = Field(ge=0)
    prompt_token_ids: list[int] = Field(default_factory=list)
    completion_token_ids: list[int] = Field(default_factory=list)
    logprobs: list[float] = Field(default_factory=list)
    tool_name: str | None = None
    tool_arguments: str | None = None
    observation: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RewardSignal(BaseModel):
    name: str
    value: float
    source: str = "outcome"


class Episode(BaseModel):
    schema_version: int = 1
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    task_id: str
    agent_id: str | None = None
    model_id: str | None = None
    status: Literal["completed", "failed", "cancelled"] = "completed"
    steps: list[TraceStep] = Field(min_length=1)
    rewards: list[RewardSignal] = Field(default_factory=list)
    final_reward: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=now)

    @model_validator(mode="after")
    def validate_trainability(self) -> "Episode":
        if self.final_reward is None:
            reward = next(
                (item.value for item in reversed(self.rewards) if item.name == "outcome"),
                None,
            )
            self.final_reward = reward
        if self.final_reward is None:
            raise ValueError("episode must provide final_reward or an outcome reward")
        for step in self.steps:
            if not step.prompt_token_ids:
                raise ValueError(f"step {step.index} is missing prompt_token_ids")
            if not step.completion_token_ids:
                raise ValueError(f"step {step.index} is missing completion_token_ids")
            if step.logprobs and len(step.logprobs) != len(step.completion_token_ids):
                raise ValueError(
                    f"step {step.index} logprobs do not align with completion tokens"
                )
        return self

    def digest(self) -> str:
        payload = self.model_dump(mode="json")
        encoded = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


class CaptureRunRequest(BaseModel):
    harness: HarnessId
    name: str = Field(min_length=1, max_length=120)
    agent_id: str | None = None
    upstream_base_url: str | None = None
    # Local capture sources (OpenTalos / external Agent): specific trace/session
    # IDs to import. None keeps the default recent-N import; [] imports nothing.
    trace_ids: list[str] | None = None


class EpisodeBatch(BaseModel):
    episodes: list[Episode] = Field(min_length=1)


class DatasetBuildRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    capture_run_id: str | None = None
    episode_ids: list[str] = Field(default_factory=list)


class TrainingJobRequest(BaseModel):
    dataset_id: str
    harness: HarnessId
    backend: BackendId
    algorithm: str = "grpo"
    model: str = "Qwen/Qwen3-0.6B"
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    auto_regression: "AutoRegressionConfig | None" = None


class RegressionGate(BaseModel):
    minimum_delta: float = 0.0
    minimum_pass_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    maximum_regressions: int = Field(default=0, ge=0)
    minimum_cases: int = Field(default=1, ge=1)
    allow_simulated: bool = False


class AutoRegressionConfig(BaseModel):
    baseline_model: str = Field(min_length=1)
    candidate_model: str | None = None
    gate: RegressionGate = Field(default_factory=RegressionGate)
    hyperparameters: dict[str, Any] = Field(default_factory=dict)


class EvaluationJobRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    training_job_id: str
    baseline_model: str = Field(min_length=1)
    candidate_model: str | None = None
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    gate: RegressionGate = Field(default_factory=RegressionGate)


class EvaluationReleaseRequest(BaseModel):
    status: ReleaseStatus
    label: str | None = Field(default=None, max_length=120)
    channel: str = Field(default="production", min_length=1, max_length=64)


class HarnessCapability(BaseModel):
    id: HarnessId
    name: str
    available: bool
    reason: str | None = None
    capabilities: list[str] = Field(default_factory=list)


class BackendCapability(BaseModel):
    id: BackendId
    name: str
    available: bool
    reason: str | None = None
    capabilities: list[str] = Field(default_factory=list)


class EvaluationCapability(BaseModel):
    available: bool
    reason: str | None = None
    capabilities: list[str] = Field(default_factory=list)


class RegistryCapability(BaseModel):
    backend: str
    available: bool
    reason: str | None = None
    capabilities: list[str] = Field(default_factory=list)


class CapabilitiesResponse(BaseModel):
    harnesses: list[HarnessCapability]
    capture_sources: list[HarnessCapability] = Field(default_factory=list)
    backends: list[BackendCapability]
    supported_pairs: list[dict[str, str]]
    evaluation_worker: EvaluationCapability
    model_registry: RegistryCapability
