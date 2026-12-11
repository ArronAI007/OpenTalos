"""Run one deterministic evaluation task and persist its report."""

from __future__ import annotations

import json
import os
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
    )
    with Workspace(task) as workspace:
        result = await execute(
            workspace,
            workspace.render_turns(),
            task.timeout_seconds,
        )
        final_state_score = await workspace.evaluate(
            task.final_state,
            page_client=page_client,
        )
    manifest.ended_at = now()
    reply_score, tool_score = score_run(task, result)
    return EvalRun(
        manifest=manifest,
        result=result,
        score=reply_score,
        tool_score=tool_score,
        final_state_score=final_state_score,
    )


def score_reply(reply: str | None, task: EvalTask, *, completed: bool) -> ReplyScore:
    if not completed or reply is None:
        return ReplyScore(passed=False)
    expectation = task.expected_reply
    candidate = reply if expectation.case_sensitive else reply.casefold()
    missing = [
        term
        for term in expectation.contains
        if (term if expectation.case_sensitive else term.casefold()) not in candidate
    ]
    forbidden = [
        term
        for term in expectation.not_contains
        if (term if expectation.case_sensitive else term.casefold()) in candidate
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
    return ToolScore(
        passed=(
            not missing
            and not forbidden
            and not max_calls_exceeded
            and not max_failures_exceeded
        ),
        missing=missing,
        forbidden=forbidden,
        call_count=call_count,
        failure_count=failure_count,
        max_calls_exceeded=max_calls_exceeded,
        max_failures_exceeded=max_failures_exceeded,
    )


def score_run(task: EvalTask, result: AgentTurnResult) -> tuple[ReplyScore, ToolScore]:
    return (
        score_reply(
            result.reply,
            task,
            completed=result.status == "completed",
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
