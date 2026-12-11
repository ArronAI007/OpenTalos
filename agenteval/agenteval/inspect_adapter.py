"""Inspect AI adapter for OpenTalos tasks and public-API runs."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path
from typing import Any

from .client import OpenTalosClient
from .domain import (
    AgentTurnResult,
    EvalRun,
    EvalTask,
    EvaluationTarget,
    FinalStateScore,
)
from .external_runner import ExternalAgentRunner
from .runner import EvalRunner, score_run


def inspect_available() -> bool:
    return importlib.util.find_spec("inspect_ai") is not None


def _install_headless_readline() -> None:
    """Avoid importing interactive readline in long-running eval workers.

    Some embedded Python distributions ship a broken readline extension while
    Inspect AI only imports it to improve its interactive console. Evaluation is
    headless, so a no-op compatibility module is sufficient.
    """

    if "readline" not in sys.modules:
        sys.modules["readline"] = types.ModuleType("readline")


_install_headless_readline()

from inspect_ai import Task, eval as inspect_eval  # noqa: E402
from inspect_ai.dataset import MemoryDataset, Sample  # noqa: E402
from inspect_ai.model import (  # noqa: E402
    ChatMessageAssistant,
    ChatMessageUser,
    ModelOutput,
    ModelUsage,
)
from inspect_ai.scorer import Score, Target, accuracy, scorer, stderr  # noqa: E402
from inspect_ai.solver import Generate, TaskState, solver  # noqa: E402


def build_inspect_task(
    task: EvalTask,
    *,
    base_url: str,
    name: str | None = None,
    target: EvaluationTarget | None = None,
) -> Task:
    resolved_target = target or EvaluationTarget(
        kind="opentalos",
        target_id="opentalos",
        agent_id=task.agent_id,
    )
    sample = Sample(
        input=task.turns[0].content,
        target="\n".join(task.expected_reply.contains),
        id=task.id,
        metadata={
            "opentalos_task": task.model_dump(mode="json"),
            "opentalos_base_url": base_url,
            "opentalos_target": resolved_target.model_dump(mode="json"),
        },
    )
    return Task(
        dataset=MemoryDataset([sample], name=task.name),
        solver=_target_solver(base_url=base_url, target=resolved_target),
        scorer=open_talos_scorer(),
        name=name or task.id,
        description=task.description,
        metadata={
            "adapter": (
                "opentalos-http-v1"
                if resolved_target.kind == "opentalos"
                else "external-process-v1"
            ),
            "task_id": task.id,
            "target_kind": resolved_target.kind,
            "target_id": resolved_target.target_id,
        },
    )


@solver
def open_talos_solver(
    *,
    base_url: str,
    target: EvaluationTarget | None = None,
):
    async def solve(state: TaskState, _generate: Generate) -> TaskState:
        task = task_from_state(state)
        resolved_target = target or target_from_state(state)
        async with OpenTalosClient(base_url) as client:
            run = await EvalRunner(client, target=resolved_target).run(task)
        apply_eval_run_to_state(state, task, run)
        return state

    return solve


@solver
def external_agent_solver(*, target: EvaluationTarget):
    async def solve(state: TaskState, _generate: Generate) -> TaskState:
        task = task_from_state(state)
        run = await ExternalAgentRunner(target).run(task)
        apply_eval_run_to_state(state, task, run)
        return state

    return solve


@scorer(metrics=[accuracy(), stderr()], name="opentalos_deterministic")
def open_talos_scorer():
    async def score(state: TaskState, _target: Target) -> Score:
        task = task_from_state(state)
        raw = state.metadata.get("opentalos_run")
        if not isinstance(raw, dict):
            return Score(
                value=0,
                reason="scoring_failed",
                explanation="OpenTalos run metadata is missing",
            )
        try:
            result = AgentTurnResult.model_validate(raw)
        except ValueError as error:
            return Score(
                value=0,
                reason="scoring_failed",
                explanation=f"invalid OpenTalos run metadata: {error}",
            )
        final_state_score = FinalStateScore()
        raw_eval_run = state.metadata.get("opentalos_eval_run")
        if isinstance(raw_eval_run, dict):
            try:
                final_state_score = EvalRun.model_validate(raw_eval_run).final_state_score
            except ValueError as error:
                return Score(
                    value=0,
                    reason="scoring_failed",
                    explanation=f"invalid OpenTalos evaluation metadata: {error}",
                )
        reply_score, tool_score = score_run(task, result)
        passed = (
            reply_score.passed
            and tool_score.passed
            and final_state_score.passed
        )
        details = {
            "reply": reply_score.model_dump(mode="json"),
            "tools": tool_score.model_dump(mode="json"),
            "final_state": final_state_score.model_dump(mode="json"),
            "session_id": result.session_id,
            "status": result.status,
            "turns": len(result.turns),
            "usage": result.usage,
        }
        return Score(
            value=1 if passed else 0,
            answer=result.reply,
            explanation=json.dumps(details, ensure_ascii=False, sort_keys=True),
            metadata=details,
        )

    return score


def task_from_state(state: TaskState) -> EvalTask:
    raw = state.metadata.get("opentalos_task")
    if not isinstance(raw, dict):
        raise ValueError("Inspect sample is missing opentalos_task metadata")
    return EvalTask.model_validate(raw)


def target_from_state(state: TaskState) -> EvaluationTarget:
    raw = state.metadata.get("opentalos_target")
    if not isinstance(raw, dict):
        return EvaluationTarget()
    return EvaluationTarget.model_validate(raw)


def apply_run_to_state(
    state: TaskState,
    task: EvalTask,
    result: AgentTurnResult,
) -> None:
    state.metadata["opentalos_run"] = result.model_dump(mode="json")
    state.completed = result.status == "completed"
    state.messages = []
    for turn in result.turns:
        if turn.index < len(task.turns):
            state.messages.append(
                ChatMessageUser(content=task.turns[turn.index].content, source="input")
            )
        if turn.reply is not None:
            state.messages.append(
                ChatMessageAssistant(
                    content=turn.reply,
                    model=result.usage.get("model") or "opentalos",
                    source="generate",
                )
            )
    state.output = ModelOutput.from_content(
        model="opentalos",
        content=result.reply or "",
        stop_reason="stop" if result.status == "completed" else "unknown",
        error=result.error,
    )
    state.output.usage = ModelUsage(
        input_tokens=_int_usage(result.usage.get("prompt_tokens")),
        output_tokens=_int_usage(result.usage.get("completion_tokens")),
        total_tokens=_int_usage(result.usage.get("total_tokens")),
        total_cost=_float_usage(result.usage.get("cost")),
    )


def apply_eval_run_to_state(
    state: TaskState,
    task: EvalTask,
    run: EvalRun,
) -> None:
    apply_run_to_state(state, task, run.result)
    state.metadata["opentalos_eval_run"] = run.model_dump(mode="json")


def run_inspect_eval(
    task: EvalTask,
    *,
    base_url: str,
    log_dir: Path | str | None = None,
    display: str = "none",
    target: EvaluationTarget | None = None,
) -> list[Any]:
    return inspect_eval(
        build_inspect_task(task, base_url=base_url, target=target),
        model="mockllm/model",
        display=display,
        log_dir=str(log_dir) if log_dir is not None else None,
    )


def run_inspect_eval_record(
    task: EvalTask,
    *,
    base_url: str,
    log_dir: Path | str | None = None,
    target: EvaluationTarget | None = None,
) -> EvalRun:
    logs = run_inspect_eval(
        task,
        base_url=base_url,
        log_dir=log_dir,
        display="none",
        target=target,
    )
    if not logs:
        raise RuntimeError("Inspect AI returned no evaluation log")
    samples = logs[0].samples or []
    if not samples:
        raise RuntimeError("Inspect AI evaluation produced no sample")
    raw = samples[0].metadata.get("opentalos_eval_run")
    if not isinstance(raw, dict):
        raise RuntimeError("Inspect AI sample is missing OpenTalos evaluation metadata")
    return EvalRun.model_validate(raw)


def _target_solver(*, base_url: str, target: EvaluationTarget):
    if target.kind == "external":
        return external_agent_solver(target=target)
    return open_talos_solver(base_url=base_url, target=target)


def _int_usage(value: object) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _float_usage(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
