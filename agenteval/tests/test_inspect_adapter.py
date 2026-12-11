from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

if importlib.util.find_spec("inspect_ai") is None:
    pytest.skip(
        "install the inspect extra to test the Inspect AI adapter",
        allow_module_level=True,
    )

from agenteval.client import OpenTalosClient  # noqa: E402
from agenteval.cli import _inspect_passed  # noqa: E402
from agenteval.domain import (  # noqa: E402
    AgentTurnResult,
    EvalRun,
    EvalRunManifest,
    EvalTask,
    EvaluationTarget,
    FinalStateScore,
    ReplyScore,
    StateCheckResult,
    ToolCallSummary,
    ToolScore,
    TurnResult,
)
from agenteval.inspect_adapter import (  # noqa: E402
    apply_eval_run_to_state,
    apply_run_to_state,
    build_inspect_task,
    open_talos_scorer,
    run_inspect_eval,
    run_inspect_eval_record,
)

from inspect_ai.model import ChatMessageUser  # noqa: E402
from inspect_ai.scorer import Target  # noqa: E402
from inspect_ai.solver import TaskState  # noqa: E402


def _task(turns: list[str] | None = None) -> EvalTask:
    contents = turns or ["first", "reply exactly"]
    return EvalTask.model_validate(
        {
            "id": "inspect-smoke",
            "name": "Inspect smoke",
            "turns": [{"content": content} for content in contents],
            "expected_reply": {"contains": ["OPEN-TALOS-EVAL-OK"]},
            "expected_tools": {"required_tools": ["read"], "max_calls": 1},
        }
    )


def _result(*, task_id: str = "task-1") -> AgentTurnResult:
    return AgentTurnResult(
        task_id=task_id,
        session_id="session-1",
        reply="OPEN-TALOS-EVAL-OK",
        status="completed",
        latency_ms=17,
        usage={"total_tokens": 9, "prompt_tokens": 4, "completion_tokens": 5},
        tool_calls=[
            ToolCallSummary(turn_index=1, call_id="call-1", name="read", ok=True)
        ],
        turns=[
            TurnResult(index=0, instruction="first", reply="ack", status="completed"),
            TurnResult(
                index=1,
                instruction="reply exactly",
                reply="OPEN-TALOS-EVAL-OK",
                status="completed",
            ),
        ],
    )


def _state(task: EvalTask) -> TaskState:
    return TaskState(
        model="mockllm/model",
        sample_id=task.id,
        epoch=1,
        input=task.turns[0].content,
        messages=[ChatMessageUser(content=task.turns[0].content, source="input")],
        metadata={"opentalos_task": task.model_dump(mode="json")},
    )


def test_build_inspect_task_exports_the_eval_contract() -> None:
    task = _task()

    inspect_task = build_inspect_task(task, base_url="http://opentalos.test")

    sample = inspect_task.dataset[0]
    assert inspect_task.name == "inspect-smoke"
    assert sample.id == "inspect-smoke"
    assert sample.input == "first"
    assert sample.metadata["opentalos_base_url"] == "http://opentalos.test"
    assert sample.metadata["opentalos_task"]["turns"][1]["content"] == "reply exactly"


async def test_scorer_uses_reply_and_tool_evidence() -> None:
    task = _task()
    state = _state(task)
    apply_run_to_state(state, task, _result())

    score = await open_talos_scorer()(state, Target(""))

    assert score.value == 1
    assert score.answer == "OPEN-TALOS-EVAL-OK"
    assert score.metadata["session_id"] == "session-1"
    assert [message.role for message in state.messages] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]


def test_inspect_eval_runs_with_open_talos_adapter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_run_turns(self, turns, **kwargs):
        assert turns == ["first", "reply exactly"]
        return _result()

    monkeypatch.setattr(OpenTalosClient, "run_turns", fake_run_turns)
    trace_dir = tmp_path / "inspect-traces"
    trace_dir.mkdir()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "inspect-data"))
    monkeypatch.setenv("INSPECT_TRACE_FILE", str(trace_dir / "trace.log"))

    logs = run_inspect_eval(
        _task(),
        base_url="http://opentalos.test",
        log_dir=tmp_path / "inspect-logs",
    )

    assert len(logs) == 1
    assert logs[0].status == "success"
    assert logs[0].results is not None
    assert logs[0].results.scores[0].metrics["accuracy"].value == 1.0


def test_inspect_eval_record_returns_unified_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_run_turns(self, turns, **kwargs):
        assert turns == ["first", "reply exactly"]
        return _result()

    monkeypatch.setattr(OpenTalosClient, "run_turns", fake_run_turns)
    trace_dir = tmp_path / "inspect-traces"
    trace_dir.mkdir()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "inspect-data"))
    monkeypatch.setenv("INSPECT_TRACE_FILE", str(trace_dir / "trace.log"))

    run = run_inspect_eval_record(
        _task(),
        base_url="http://opentalos.test",
        log_dir=tmp_path / "inspect-logs",
    )

    assert run.result.session_id == "session-1"
    assert run.result.reply == "OPEN-TALOS-EVAL-OK"
    assert run.score.passed is True
    assert run.tool_score.passed is True


def test_inspect_eval_record_runs_external_agent_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = EvalTask.model_validate(
        {
            "id": "inspect-external",
            "name": "Inspect external Agent",
            "turns": [{"content": "Create result.txt."}],
            "expected_reply": {"contains": ["EXTERNAL-INSPECT-OK"]},
            "final_state": {
                "files": [
                    {
                        "path": "result.txt",
                        "contains": ["EXTERNAL-INSPECT-OK"],
                    }
                ]
            },
        }
    )
    target = EvaluationTarget(
        kind="external",
        target_id="inspect-agent",
        command=[
            sys.executable,
            "-c",
            (
                "import pathlib,sys; sys.stdin.read(); "
                "pathlib.Path('result.txt').write_text("
                "'EXTERNAL-INSPECT-OK', encoding='utf-8'); "
                "print('EXTERNAL-INSPECT-OK')"
            ),
        ],
    )
    trace_dir = tmp_path / "inspect-traces"
    trace_dir.mkdir()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "inspect-data"))
    monkeypatch.setenv("INSPECT_TRACE_FILE", str(trace_dir / "trace.log"))

    run = run_inspect_eval_record(
        task,
        base_url="external://inspect-agent",
        log_dir=tmp_path / "inspect-logs",
        target=target,
    )

    assert run.passed is True
    assert run.manifest.target_kind == "external"
    assert run.manifest.target_id == "inspect-agent"
    assert run.final_state_score.passed is True


def test_inspect_cli_requires_a_passing_sample_score() -> None:
    passing = SimpleNamespace(
        status="success",
        samples=[SimpleNamespace(scores={"opentalos_deterministic": SimpleNamespace(value=1)})],
    )
    failing = SimpleNamespace(
        status="success",
        samples=[SimpleNamespace(scores={"opentalos_deterministic": SimpleNamespace(value=0)})],
    )

    assert _inspect_passed([passing]) is True
    assert _inspect_passed([failing]) is False
    assert _inspect_passed([]) is False


async def test_inspect_scorer_fails_on_failed_final_state() -> None:
    task = _task()
    state = _state(task)
    result = _result()
    run = EvalRun(
        manifest=EvalRunManifest(
            task_id=task.id,
            task_name=task.name,
            task_schema_version=1,
            base_url="http://opentalos.test",
        ),
        result=result,
        score=ReplyScore(passed=True),
        tool_score=ToolScore(passed=True, call_count=1),
        final_state_score=FinalStateScore(
            passed=False,
            checks=[
                StateCheckResult(
                    kind="file",
                    target="result.txt",
                    passed=False,
                    detail="missing",
                )
            ],
        ),
    )
    apply_eval_run_to_state(state, task, run)

    score = await open_talos_scorer()(state, Target(""))

    assert score.value == 0
    assert score.metadata["final_state"]["passed"] is False
