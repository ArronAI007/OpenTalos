"""Versioned evaluation contracts shared by the runner and future Inspect AI plugin."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


SCHEMA_VERSION = 1


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TaskTurn(BaseModel):
    content: str = Field(min_length=1)


class ReplyExpectation(BaseModel):
    """Deterministic reply checks used by the first evaluation slice."""

    contains: list[str] = Field(default_factory=list)
    not_contains: list[str] = Field(default_factory=list)
    case_sensitive: bool = False

    @model_validator(mode="after")
    def reject_blank_terms(self) -> "ReplyExpectation":
        for term in [*self.contains, *self.not_contains]:
            if not term.strip():
                raise ValueError("reply expectations must not contain blank terms")
        return self


class EvalTask(BaseModel):
    """One reproducible evaluation task.

    Multi-turn tasks are intentionally accepted by the schema now, but the first
    HTTP runner rejects more than one turn until Session reuse is implemented.
    """

    schema_version: Literal[1] = SCHEMA_VERSION
    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    turns: list[TaskTurn] = Field(min_length=1)
    agent_id: str | None = None
    timeout_seconds: float = Field(default=120.0, gt=0, le=1800)
    expected_reply: ReplyExpectation = Field(default_factory=ReplyExpectation)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ToolCallSummary(BaseModel):
    call_id: str | None = None
    name: str
    ok: bool | None = None


class AgentTurnResult(BaseModel):
    task_id: str
    session_id: str | None = None
    reply: str | None = None
    status: Literal["completed", "failed", "stopped"] = "failed"
    latency_ms: int = 0
    usage: dict[str, Any] = Field(default_factory=dict)
    tool_calls: list[ToolCallSummary] = Field(default_factory=list)
    error: str | None = None


class ReplyScore(BaseModel):
    passed: bool
    missing: list[str] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)


class EvalRunManifest(BaseModel):
    schema_version: Literal[1] = SCHEMA_VERSION
    run_id: str = Field(default_factory=lambda: uuid4().hex)
    task_id: str
    task_name: str
    task_schema_version: int
    adapter: str = "opentalos-http-v1"
    base_url: str
    agent_id: str | None = None
    model_name: str | None = None
    started_at: str = Field(default_factory=now)
    ended_at: str | None = None


class EvalRun(BaseModel):
    schema_version: Literal[1] = SCHEMA_VERSION
    manifest: EvalRunManifest
    result: AgentTurnResult
    score: ReplyScore


class UnsupportedTaskError(ValueError):
    """Raised when a task uses a contract not implemented by this runner."""


def load_task(path: Path | str) -> EvalTask:
    task_path = Path(path)
    try:
        raw = task_path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"could not read task file: {task_path}") from error
    try:
        return EvalTask.model_validate_json(raw)
    except ValueError as error:
        raise ValueError(f"invalid evaluation task: {task_path}: {error}") from error
