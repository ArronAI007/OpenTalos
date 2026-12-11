from __future__ import annotations

from pathlib import Path

from agenteval.domain import AgentTurnResult, EvalTask, ToolCallSummary, TurnResult
from agenteval.runner import EvalRunner, load_report, score_reply, score_tools, write_report


class FakeClient:
    base_url = "http://opentalos.test"

    async def model_name(self) -> str:
        return "mock-model"

    async def run_turns(self, turns: list[str], **kwargs) -> AgentTurnResult:
        assert turns == ["first", "reply exactly"]
        assert kwargs["timeout_seconds"] == 5
        return AgentTurnResult(
            task_id="task-1",
            session_id="session-1",
            reply="OPEN-TALOS-EVAL-OK",
            status="completed",
            latency_ms=17,
            usage={"total_tokens": 9},
            tool_calls=[
                ToolCallSummary(
                    turn_index=1,
                    call_id="c1",
                    name="read",
                    ok=True,
                )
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


def _task() -> EvalTask:
    return EvalTask.model_validate(
        {
            "id": "smoke",
            "name": "smoke",
            "turns": [{"content": "first"}, {"content": "reply exactly"}],
            "timeout_seconds": 5,
            "expected_reply": {
                "contains": ["open-talos-eval-ok"],
                "not_contains": ["failed"],
            },
            "expected_tools": {
                "required_tools": ["read"],
                "forbidden_tools": ["danger"],
                "max_calls": 1,
                "max_failures": 0,
            },
        }
    )


async def test_runner_builds_a_passing_report(tmp_path: Path) -> None:
    run = await EvalRunner(FakeClient()).run(_task())

    assert run.score.passed is True
    assert run.manifest.model_name == "mock-model"
    assert run.manifest.turn_count == 2
    assert run.result.session_id == "session-1"
    assert run.result.usage["total_tokens"] == 9
    assert run.tool_score.passed is True
    assert run.passed is True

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


def test_score_tools_checks_required_forbidden_and_budgets() -> None:
    task = _task()
    result = AgentTurnResult(
        task_id="task-1",
        status="failed",
        tool_calls=[
            ToolCallSummary(turn_index=0, name="danger", ok=False),
            ToolCallSummary(turn_index=1, name="other", ok=False),
        ],
    )

    score = score_tools(result, task)

    assert score.passed is False
    assert score.missing == ["read"]
    assert score.forbidden == ["danger"]
    assert score.call_count == 2
    assert score.failure_count == 2
    assert score.max_calls_exceeded is True
    assert score.max_failures_exceeded is True


def test_load_report_accepts_the_first_pr_schema(tmp_path: Path) -> None:
    path = tmp_path / "legacy.json"
    path.write_text(
        """
        {
          "schema_version": 1,
          "manifest": {
            "schema_version": 1,
            "run_id": "legacy",
            "task_id": "task",
            "task_name": "task",
            "task_schema_version": 1,
            "base_url": "http://opentalos.test",
            "started_at": "2026-12-09T00:00:00+00:00"
          },
          "result": {
            "task_id": "task",
            "reply": "ok",
            "status": "completed"
          },
          "score": {"passed": true}
        }
        """,
        encoding="utf-8",
    )

    report = load_report(path)

    assert report.passed is True
    assert report.tool_score.passed is True


def test_gaia_scoring_normalizes_case_dashes_and_markdown() -> None:
    task = EvalTask.model_validate(
        {
            "id": "gaia-normalize",
            "name": "GAIA normalization",
            "turns": [{"content": "question"}],
            "expected_reply": {
                "contains": ["Mapping Human Oriented Information to Software Agents"],
                "case_sensitive": True,
            },
            "metadata": {"benchmark_id": "gaia", "source": "hf:gaia-text-only"},
        }
    )
    reply = (
        '**“Mapping Human–Oriented Information to Software Agents '
        'for Online Systems Usage”** (2001).'
    )
    assert score_reply(reply, task, completed=True).passed is True

    backtick = EvalTask.model_validate(
        {
            "id": "gaia-backtick",
            "name": "backtick",
            "turns": [{"content": "question"}],
            "expected_reply": {"contains": ["backtick"], "case_sensitive": True},
            "metadata": {"benchmark_id": "gaia", "source": "hf:gaia-text-only"},
        }
    )
    assert score_reply("Backtick (`)", backtick, completed=True).passed is True
