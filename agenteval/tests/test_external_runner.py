from __future__ import annotations

import sys

from agenteval.domain import EvalTask, EvaluationTarget
from agenteval.external_runner import ExternalAgentRunner


async def test_external_agent_uses_workspace_and_final_state_assertions() -> None:
    task = EvalTask.model_validate(
        {
            "id": "external-smoke",
            "name": "external smoke",
            "turns": [{"content": "Create result.txt in the evaluation workspace."}],
            "expected_reply": {"contains": ["EXTERNAL-OK"]},
            "final_state": {
                "files": [
                    {
                        "path": "result.txt",
                        "contains": ["EXTERNAL-OK"],
                    }
                ]
            },
        }
    )
    target = EvaluationTarget(
        kind="external",
        target_id="test-agent",
        label="Test Agent",
        command=[
            sys.executable,
            "-c",
            (
                "import pathlib,sys; "
                "prompt=sys.stdin.read(); "
                "assert prompt; "
                "pathlib.Path('result.txt').write_text('EXTERNAL-OK', encoding='utf-8'); "
                "print('EXTERNAL-OK')"
            ),
        ],
    )

    run = await ExternalAgentRunner(target).run(task)

    assert run.passed is True
    assert run.result.status == "completed"
    assert run.result.reply == "EXTERNAL-OK"
    assert run.manifest.target_kind == "external"
    assert run.manifest.target_id == "test-agent"
    assert run.final_state_score.checks[0].passed is True


async def test_external_agent_failure_preserves_stderr() -> None:
    task = EvalTask.model_validate(
        {
            "id": "external-failure",
            "name": "external failure",
            "turns": [{"content": "fail"}],
        }
    )
    target = EvaluationTarget(
        kind="external",
        target_id="failing-agent",
        command=[
            sys.executable,
            "-c",
            "import sys; sys.stdin.read(); print('boom', file=sys.stderr); raise SystemExit(7)",
        ],
    )

    run = await ExternalAgentRunner(target).run(task)

    assert run.result.status == "failed"
    assert run.result.error == "boom"
    assert run.passed is False


async def test_external_agent_timeout_keeps_the_partial_reply() -> None:
    task = EvalTask.model_validate(
        {
            "id": "external-timeout",
            "name": "external timeout",
            "turns": [{"content": "think slowly"}],
            "timeout_seconds": 1,
        }
    )
    target = EvaluationTarget(
        kind="external",
        target_id="slow-agent",
        command=[
            sys.executable,
            "-c",
            (
                "import sys,time; "
                "sys.stdin.read(); "
                "print('partial answer', flush=True); "
                "time.sleep(30)"
            ),
        ],
    )

    run = await ExternalAgentRunner(target).run(task)

    assert run.result.status == "failed"
    assert run.result.timed_out is True
    assert "exceeded 1s" in (run.result.error or "")
    # The bytes written before the deadline survive instead of being dropped.
    assert run.result.reply == "partial answer"
    assert run.result.turns[0].timed_out is True


async def test_external_agent_honours_a_per_target_timeout_override() -> None:
    task = EvalTask.model_validate(
        {
            "id": "external-override",
            "name": "external override",
            "turns": [{"content": "hi"}],
            "timeout_seconds": 1,
        }
    )
    target = EvaluationTarget(
        kind="external",
        target_id="patient-agent",
        timeout_seconds=30,
        command=[
            sys.executable,
            "-c",
            "import sys,time; sys.stdin.read(); time.sleep(2); print('SLOW-OK')",
        ],
    )

    run = await ExternalAgentRunner(target).run(task)

    assert run.manifest.timeout_seconds == 30
    assert run.result.status == "completed"
    assert run.result.reply == "SLOW-OK"
