"""Run one deterministic evaluation task and persist its report."""

from __future__ import annotations

import json
import os
import re
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import httpx

from .client import OpenTalosClient
from .domain import (
    AgentTurnResult,
    EvalRun,
    EvalRunManifest,
    EvalTask,
    EvaluationTarget,
    ReplyScore,
    ToolScore,
    now,
)
from .policy import (
    is_record_task,
    resolve_timeout_seconds,
    tool_evidence_required,
)
from .policy import is_gaia as _is_gaia_task
from .workspace import Workspace


BackendRun = Callable[
    [Workspace, Sequence[str], float],
    Awaitable[AgentTurnResult],
]


class EvalRunner:
    def __init__(
        self,
        client: OpenTalosClient,
        *,
        page_client: httpx.AsyncClient | None = None,
        target: EvaluationTarget | None = None,
    ) -> None:
        self.client = client
        self.page_client = page_client
        self.target = target or EvaluationTarget(
            kind="opentalos",
            target_id="opentalos",
        )

    async def run(self, task: EvalTask) -> EvalRun:
        async def execute(
            _workspace: Workspace,
            turns: Sequence[str],
            timeout_seconds: float,
        ) -> AgentTurnResult:
            return await self.client.run_turns(
                turns,
                agent_id=self.target.agent_id or task.agent_id,
                timeout_seconds=timeout_seconds,
            )

        return await run_evaluation_task(
            task,
            execute,
            adapter="opentalos-http-v1",
            base_url=self.client.base_url,
            target=self.target,
            model_name=await self.client.model_name(),
            page_client=self.page_client,
        )


async def run_evaluation_task(
    task: EvalTask,
    execute: BackendRun,
    *,
    adapter: str,
    base_url: str,
    target: EvaluationTarget,
    model_name: str | None = None,
    page_client: httpx.AsyncClient | None = None,
) -> EvalRun:
    workspace_enabled = bool(
        task.workspace.files
        or task.workspace.databases
        or task.final_state.files
        or task.final_state.databases
        or task.final_state.pages
    )
    benchmark_id = task.metadata.get("benchmark_id")
    timeout_seconds = resolve_timeout_seconds(task, target)
    manifest = EvalRunManifest(
        task_id=task.id,
        task_name=task.name,
        task_schema_version=task.schema_version,
        adapter=adapter,
        base_url=base_url,
        agent_id=target.agent_id,
        target_kind=target.kind,
        target_id=target.target_id,
        target_label=target.label,
        benchmark_id=str(benchmark_id) if benchmark_id is not None else None,
        model_name=model_name,
        turn_count=len(task.turns),
        workspace_enabled=workspace_enabled,
        timeout_seconds=timeout_seconds,
        scoring_mode="record" if is_record_task(task) else "auto",
    )
    with Workspace(task) as workspace:
        result = await execute(
            workspace,
            workspace.render_turns(),
            timeout_seconds,
        )
        # Code benchmarks execute model-written code inside the task
        # workspace, so grading has to happen before the workspace is removed.
        reply_score, tool_score = score_run(
            task,
            result,
            workspace_root=workspace.root,
        )
        final_state_score = await workspace.evaluate(
            task.final_state,
            page_client=page_client,
        )
    manifest.ended_at = now()
    return EvalRun(
        manifest=manifest,
        result=result,
        score=reply_score,
        tool_score=tool_score,
        final_state_score=final_state_score,
    )


def _gaia_task(task: EvalTask) -> bool:
    return _is_gaia_task(task)


def _normalize_answer(text: str, *, gaia: bool, case_sensitive: bool) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    if gaia:
        # GAIA answers are human-written prose: smart quotes, en/em dashes and
        # Markdown emphasis should not decide pass/fail.
        for char in ("\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2015", "\u2212", "-"):
            normalized = normalized.replace(char, " ")
        for char in ("*", "_", "`", "“", "”", "‘", "’"):
            normalized = normalized.replace(char, "")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized if case_sensitive else normalized.casefold()


def score_reply(
    reply: str | None,
    task: EvalTask,
    *,
    completed: bool,
    workspace_root: Path | None = None,
) -> ReplyScore:
    if not completed or reply is None:
        return ReplyScore(passed=False)
    expectation = task.expected_answer
    if expectation.mode is not None:
        from .grading import grade_answer

        passed = grade_answer(
            task,
            reply,
            completed=completed,
            workspace_root=workspace_root,
        )
        if passed:
            return ReplyScore(passed=True)
        expected = expectation.answer or f"code:{expectation.entry_point}"
        return ReplyScore(passed=False, missing=[expected])
    expectation = task.expected_reply
    gaia = _gaia_task(task)
    case_sensitive = expectation.case_sensitive and not gaia
    candidate = _normalize_answer(
        reply,
        gaia=gaia,
        case_sensitive=case_sensitive,
    )
    def comparable(term: str) -> str:
        return _normalize_answer(term, gaia=gaia, case_sensitive=case_sensitive)
    missing = [
        term for term in expectation.contains if comparable(term) not in candidate
    ]
    forbidden = [
        term for term in expectation.not_contains if comparable(term) in candidate
    ]
    return ReplyScore(
        passed=not missing and not forbidden,
        missing=missing,
        forbidden=forbidden,
    )


def score_tools(result: AgentTurnResult, task: EvalTask) -> ToolScore:
    expectation = task.expected_tools
    names = [call.name for call in result.tool_calls]
    missing = [name for name in expectation.required_tools if name not in names]
    forbidden = [name for name in expectation.forbidden_tools if name in names]
    call_count = len(result.tool_calls)
    failure_count = sum(call.ok is False for call in result.tool_calls)
    max_calls_exceeded = expectation.max_calls is not None and call_count > expectation.max_calls
    max_failures_exceeded = (
        expectation.max_failures is not None and failure_count > expectation.max_failures
    )
    verification_required = tool_evidence_required(task)
    verification_missing = verification_required and call_count == 0
    return ToolScore(
        passed=(
            not missing
            and not forbidden
            and not max_calls_exceeded
            and not max_failures_exceeded
            and not verification_missing
        ),
        missing=missing,
        forbidden=forbidden,
        call_count=call_count,
        failure_count=failure_count,
        max_calls_exceeded=max_calls_exceeded,
        max_failures_exceeded=max_failures_exceeded,
        verification_required=verification_required,
        verification_missing=verification_missing,
    )


def score_run(
    task: EvalTask,
    result: AgentTurnResult,
    *,
    workspace_root: Path | None = None,
) -> tuple[ReplyScore, ToolScore]:
    return (
        score_reply(
            result.reply,
            task,
            completed=result.status == "completed",
            workspace_root=workspace_root,
        ),
        score_tools(result, task),
    )


def write_report(run: EvalRun, output_dir: Path | str) -> Path:
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"run-{run.manifest.run_id}.json"
    payload = json.dumps(
        run.model_dump(mode="json"),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    _atomic_write(path, payload)
    _atomic_write(directory / "latest.json", payload)
    return path


def load_report(path: Path | str) -> EvalRun:
    return EvalRun.model_validate_json(Path(path).read_text(encoding="utf-8"))


def _atomic_write(path: Path, payload: str) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(payload + "\n", encoding="utf-8")
    os.replace(temporary, path)
