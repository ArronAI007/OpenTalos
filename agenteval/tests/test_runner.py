from __future__ import annotations

from pathlib import Path

from agenteval.domain import AgentTurnResult, EvalTask, ToolCallSummary
from agenteval.runner import EvalRunner, load_report, score_reply, write_report


class FakeClient:
    base_url = "http://opentalos.test"

    async def model_name(self) -> str:
        return "mock-model"

    async def run_turn(self, instruction: str, **kwargs) -> AgentTurnResult:
        assert instruction == "reply exactly"
        assert kwargs["timeout_seconds"] == 5
        return AgentTurnResult(
            task_id="task-1",
            session_id="session-1",
            reply="OPEN-TALOS-EVAL-OK",
            status="completed",
            latency_ms=17,
            usage={"total_tokens": 9},
            tool_calls=[ToolCallSummary(call_id="c1", name="read", ok=True)],
        )


def _task() -> EvalTask:
    return EvalTask.model_validate(
        {
            "id": "smoke",
            "name": "smoke",
            "turns": [{"content": "reply exactly"}],
            "timeout_seconds": 5,
            "expected_reply": {
                "contains": ["open-talos-eval-ok"],
                "not_contains": ["failed"],
            },
        }
    )


async def test_runner_builds_a_passing_report(tmp_path: Path) -> None:
    run = await EvalRunner(FakeClient()).run(_task())

    assert run.score.passed is True
    assert run.manifest.model_name == "mock-model"
    assert run.result.session_id == "session-1"
    assert run.result.usage["total_tokens"] == 9

    path = write_report(run, tmp_path)
    restored = load_report(path)
    assert restored == run
    assert (tmp_path / "latest.json").is_file()


def test_score_reply_reports_missing_and_forbidden_terms() -> None:
    task = _task()

    score = score_reply("operation failed", task, completed=True)

    assert score.passed is False
    assert score.missing == ["open-talos-eval-ok"]
    assert score.forbidden == ["failed"]
