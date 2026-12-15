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
    """Deterministic checks over the final reply."""

    contains: list[str] = Field(default_factory=list)
    not_contains: list[str] = Field(default_factory=list)
    case_sensitive: bool = False

    @model_validator(mode="after")
    def reject_blank_terms(self) -> "ReplyExpectation":
        for term in [*self.contains, *self.not_contains]:
            if not term.strip():
                raise ValueError("reply expectations must not contain blank terms")
        return self


class ToolExpectation(BaseModel):
    """Deterministic checks over tool calls aggregated across all turns."""

    required_tools: list[str] = Field(default_factory=list)
    forbidden_tools: list[str] = Field(default_factory=list)
    max_calls: int | None = Field(default=None, ge=0)
    max_failures: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def reject_blank_tools(self) -> "ToolExpectation":
        for name in [*self.required_tools, *self.forbidden_tools]:
            if not name.strip():
                raise ValueError("tool expectations must not contain blank names")
        return self


def _safe_relative_path(value: str) -> str:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError("workspace paths must be non-empty and relative")
    return path.as_posix()


class WorkspaceFile(BaseModel):
    path: str = Field(min_length=1)
    content: str = ""

    @model_validator(mode="after")
    def validate_path(self) -> "WorkspaceFile":
        self.path = _safe_relative_path(self.path)
        return self


class DatabaseFixture(BaseModel):
    path: str = Field(default="state.db", min_length=1)
    setup_sql: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_path(self) -> "DatabaseFixture":
        self.path = _safe_relative_path(self.path)
        return self


class WorkspaceConfig(BaseModel):
    files: list[WorkspaceFile] = Field(default_factory=list)
    databases: list[DatabaseFixture] = Field(default_factory=list)


class FileExpectation(BaseModel):
    path: str = Field(min_length=1)
    exists: bool = True
    contains: list[str] = Field(default_factory=list)
    not_contains: list[str] = Field(default_factory=list)
    sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")

    @model_validator(mode="after")
    def validate_path(self) -> "FileExpectation":
        self.path = _safe_relative_path(self.path)
        return self


class DatabaseExpectation(BaseModel):
    path: str = Field(default="state.db", min_length=1)
    query: str = Field(min_length=1)
    expected_rows: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_query(self) -> "DatabaseExpectation":
        self.path = _safe_relative_path(self.path)
        query = self.query.strip()
        if not query.lower().startswith(("select ", "with ")):
            raise ValueError("database expectations only allow read-only SELECT/WITH queries")
        if ";" in query:
            raise ValueError("database expectation queries must contain one statement")
        self.query = query
        return self


class PageExpectation(BaseModel):
    url: str = Field(min_length=1)
    status: int = Field(default=200, ge=100, le=599)
    title_contains: str | None = None
    contains: list[str] = Field(default_factory=list)
    not_contains: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_loopback_url(self) -> "PageExpectation":
        from urllib.parse import urlparse

        parsed = urlparse(self.url)
        if parsed.scheme not in {"http", "https"}:
            raise ValueError("page expectations require an HTTP(S) URL")
        if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("page expectations are restricted to loopback URLs")
        return self


class FinalStateExpectation(BaseModel):
    files: list[FileExpectation] = Field(default_factory=list)
    databases: list[DatabaseExpectation] = Field(default_factory=list)
    pages: list[PageExpectation] = Field(default_factory=list)


class AnswerExpectation(BaseModel):
    """Benchmark-style final-answer grading for one-turn LLM tasks.

    ``expected_reply.contains`` still works for custom tasks; a task that sets
    ``mode`` here is graded by the matching deterministic grader instead:

    * ``choice``  - pick the correct option letter (A/B/C/...),
    * ``numeric`` - compare the final number with ``answer`` (tolerance),
    * ``exact``   - normalized string equality with ``answer``,
    * ``contains``- normalized substring match of ``answer``,
    * ``code``    - run the official test script against the completion.
    """

    mode: Literal["choice", "numeric", "exact", "contains", "math", "code"] | None = None
    answer: str | None = None
    choices: list[str] = Field(default_factory=list)
    case_sensitive: bool = False
    tolerance: float | None = Field(default=None, ge=0)
    # ``code`` mode: the official test body (defines ``check(candidate)``) and
    # the entry point appended as ``check(entry_point)``.
    test: str | None = None
    entry_point: str | None = None

    @model_validator(mode="after")
    def validate_mode_fields(self) -> "AnswerExpectation":
        if self.mode is None:
            if self.answer is not None:
                raise ValueError("expected_answer.answer requires expected_answer.mode")
            return self
        if self.mode == "code":
            if not (self.test or "").strip():
                raise ValueError("code grading requires expected_answer.test")
            if not (self.entry_point or "").strip():
                raise ValueError("code grading requires expected_answer.entry_point")
            return self
        if not (self.answer or "").strip():
            raise ValueError(
                f"expected_answer mode {self.mode!r} requires a non-empty answer"
            )
        if self.mode == "choice":
            letter = self.answer.strip().upper()
            if len(letter) != 1 or not letter.isalpha():
                raise ValueError("choice answers must be a single option letter")
            if self.choices:
                if len(self.choices) < 2:
                    raise ValueError("choice tasks need at least two options")
                if ord(letter) - ord("A") >= len(self.choices):
                    raise ValueError(
                        f"choice answer {letter} is outside the {len(self.choices)} options"
                    )
            self.answer = letter
        if self.mode == "numeric":
            try:
                float(self.answer.strip())
            except ValueError as error:
                raise ValueError(
                    f"numeric answers must parse as a number: {self.answer!r}"
                ) from error
        return self


class EvaluationTarget(BaseModel):
    """One evaluation target: an Agent backend or a pure LLM endpoint."""

    kind: Literal["opentalos", "external", "llm"] = "opentalos"
    target_id: str = Field(default="opentalos", min_length=1, max_length=128)
    label: str | None = Field(default=None, max_length=200)
    agent_id: str | None = Field(default=None, max_length=128)
    command: list[str] | None = None
    env: dict[str, str] = Field(default_factory=dict)
    # Per-target budget override: a fast target keeps the task default, a
    # long-horizon target can buy more wall clock without patching the task.
    timeout_seconds: float | None = Field(default=None, gt=0, le=3600)
    # Pure-LLM targets (kind == "llm"): direct chat-completions call, no tools
    # and no agent loop. The API key itself is never stored in a target; only
    # the env var name that holds it.
    provider: Literal["openai-compatible", "anthropic"] | None = None
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    api_key_env: str | None = Field(default=None, max_length=128)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=65536)
    system_prompt: str | None = Field(default=None, max_length=8000)

    @model_validator(mode="after")
    def validate_external_target(self) -> "EvaluationTarget":
        if self.kind == "external":
            if not self.command:
                raise ValueError("external evaluation targets require a command")
            if not all(part.strip() for part in self.command):
                raise ValueError("external target command parts must not be blank")
        if self.kind == "llm":
            if not (self.model or "").strip():
                raise ValueError("llm evaluation targets require a model")
            if self.base_url is not None:
                from urllib.parse import urlparse

                parsed = urlparse(self.base_url)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                    raise ValueError("llm target base_url must be an http(s) URL")
        return self


class EvalTask(BaseModel):
    """One reproducible, one-or-more-turn evaluation task."""

    schema_version: Literal[1] = SCHEMA_VERSION
    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    turns: list[TaskTurn] = Field(min_length=1)
    agent_id: str | None = None
    timeout_seconds: float = Field(default=120.0, gt=0, le=3600)
    expected_reply: ReplyExpectation = Field(default_factory=ReplyExpectation)
    expected_answer: AnswerExpectation = Field(default_factory=AnswerExpectation)
    expected_tools: ToolExpectation = Field(default_factory=ToolExpectation)
    workspace: WorkspaceConfig = Field(default_factory=WorkspaceConfig)
    final_state: FinalStateExpectation = Field(default_factory=FinalStateExpectation)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ToolCallSummary(BaseModel):
    turn_index: int = Field(default=0, ge=0)
    call_id: str | None = None
    name: str
    ok: bool | None = None


class TurnResult(BaseModel):
    index: int = Field(ge=0)
    instruction: str
    reply: str | None = None
    status: Literal["completed", "failed", "stopped"] = "failed"
    latency_ms: int = 0
    usage: dict[str, Any] = Field(default_factory=dict)
    tool_calls: list[ToolCallSummary] = Field(default_factory=list)
    error: str | None = None
    timed_out: bool = False


class AgentTurnResult(BaseModel):
    task_id: str
    session_id: str | None = None
    reply: str | None = None
    status: Literal["completed", "failed", "stopped"] = "failed"
    latency_ms: int = 0
    usage: dict[str, Any] = Field(default_factory=dict)
    tool_calls: list[ToolCallSummary] = Field(default_factory=list)
    turns: list[TurnResult] = Field(default_factory=list)
    error: str | None = None
    timed_out: bool = False


class ReplyScore(BaseModel):
    passed: bool
    missing: list[str] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)


class ToolScore(BaseModel):
    passed: bool
    missing: list[str] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    call_count: int = 0
    failure_count: int = 0
    max_calls_exceeded: bool = False
    max_failures_exceeded: bool = False
    # Diagnostic only unless the operator opts into hard enforcement: tells a
    # guessed answer apart from a looked-up one.
    verification_required: bool = False
    verification_missing: bool = False


class StateCheckResult(BaseModel):
    kind: Literal["file", "database", "page"]
    target: str
    passed: bool
    detail: str


class FinalStateScore(BaseModel):
    passed: bool = True
    checks: list[StateCheckResult] = Field(default_factory=list)


class EvalRunManifest(BaseModel):
    schema_version: Literal[1] = SCHEMA_VERSION
    run_id: str = Field(default_factory=lambda: uuid4().hex)
    task_id: str
    task_name: str
    task_schema_version: int
    adapter: str = "opentalos-http-v1"
    base_url: str
    agent_id: str | None = None
    target_kind: Literal["opentalos", "external", "llm"] = "opentalos"
    target_id: str = "opentalos"
    target_label: str | None = None
    benchmark_id: str | None = None
    model_name: str | None = None
    turn_count: int = 1
    workspace_enabled: bool = False
    timeout_seconds: float | None = None
    # ``record`` means pass/fail needs the benchmark's own harness.
    scoring_mode: Literal["auto", "record"] = "auto"
    started_at: str = Field(default_factory=now)
    ended_at: str | None = None


class EvalRun(BaseModel):
    schema_version: Literal[1] = SCHEMA_VERSION
    manifest: EvalRunManifest
    result: AgentTurnResult
    score: ReplyScore
    tool_score: ToolScore = Field(default_factory=lambda: ToolScore(passed=True))
    final_state_score: FinalStateScore = Field(default_factory=FinalStateScore)

    @property
    def passed(self) -> bool:
        if self.manifest.scoring_mode == "record":
            # Record-only benchmark: this service cannot grade it.
            return False
        return (
            self.score.passed
            and self.tool_score.passed
            and self.final_state_score.passed
        )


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
