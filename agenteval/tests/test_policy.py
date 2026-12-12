from __future__ import annotations

from agenteval.domain import EvalTask, EvaluationTarget
from agenteval.policy import (
    classify_run,
    gaia_level_timeout,
    prompt_directive,
    report_timed_out,
    resolve_timeout_seconds,
    tool_evidence_required,
)


def _gaia_task(level: str, *, timeout_seconds: float = 300) -> EvalTask:
    return EvalTask.model_validate(
        {
            "id": f"gaia-level-{level}",
            "name": f"GAIA validation · Level {level}",
            "turns": [{"content": "How many?"}],
            "timeout_seconds": timeout_seconds,
            "metadata": {
                "benchmark_id": "gaia",
                "source": "hf:gaia-text-only",
                "level": level,
            },
            "expected_reply": {"contains": ["3"]},
        }
    )


def _plain_task() -> EvalTask:
    return EvalTask.model_validate(
        {
            "id": "plain",
            "name": "plain",
            "turns": [{"content": "hi"}],
            "timeout_seconds": 45,
        }
    )


def test_gaia_levels_get_progressively_longer_budgets() -> None:
    assert gaia_level_timeout(_gaia_task("1")) == 300
    assert gaia_level_timeout(_gaia_task("2")) == 600
    assert gaia_level_timeout(_gaia_task("3")) == 900
    assert gaia_level_timeout(_plain_task()) is None


def test_resolve_timeout_raises_the_stale_gaia_import_default() -> None:
    # Tasks installed before the level-aware import still carry a flat 300s.
    assert resolve_timeout_seconds(_gaia_task("2")) == 600
    assert resolve_timeout_seconds(_gaia_task("3")) == 900
    assert resolve_timeout_seconds(_gaia_task("1")) == 300
    assert resolve_timeout_seconds(_plain_task()) == 45


def test_target_override_wins_over_task_and_level_defaults() -> None:
    target = EvaluationTarget(
        kind="external",
        target_id="pi",
        command=["pi", "-p", "{prompt}"],
        timeout_seconds=1500,
    )
    assert resolve_timeout_seconds(_gaia_task("3"), target) == 1500
    fast = EvaluationTarget(
        kind="external",
        target_id="fast",
        command=["true"],
        timeout_seconds=20,
    )
    assert resolve_timeout_seconds(_gaia_task("1"), fast) == 20


def test_level_one_gaia_tasks_demand_tool_verified_answers() -> None:
    directive = prompt_directive(_gaia_task("1"))
    assert directive is not None
    assert "tool call" in directive
    assert prompt_directive(_gaia_task("1")) is not None
    # Levels 2/3 are graded on reasoning depth, not on the lookup habit.
    assert prompt_directive(_gaia_task("2")) is None
    assert prompt_directive(_plain_task()) is None


def test_tool_evidence_enforcement_is_opt_in(monkeypatch) -> None:
    monkeypatch.delenv("AGENTEVAL_REQUIRE_TOOL_EVIDENCE", raising=False)
    assert tool_evidence_required(_gaia_task("1")) is False
    monkeypatch.setenv("AGENTEVAL_REQUIRE_TOOL_EVIDENCE", "1")
    assert tool_evidence_required(_gaia_task("1")) is True
    assert tool_evidence_required(_plain_task()) is False


def test_timed_out_reports_are_recognised_from_flags_and_legacy_errors() -> None:
    assert report_timed_out(
        {"result": {"status": "failed", "timed_out": True, "error": "boom"}}
    )
    assert report_timed_out(
        {
            "result": {
                "status": "failed",
                "error": "external Agent exceeded 300s",
            }
        }
    )
    assert report_timed_out(
        {"result": {"status": "failed", "error": "OpenTalos turn 0 exceeded 120s"}}
    )
    assert not report_timed_out({"result": {"status": "completed"}})


def test_classify_run_separates_slow_from_wrong() -> None:
    timeout_report = {
        "score": {"passed": False},
        "tool_score": {"passed": True},
        "final_state_score": {"passed": True},
        "result": {"status": "failed", "error": "external Agent exceeded 300s"},
    }
    wrong_report = {
        "score": {"passed": False, "missing": ["3"]},
        "tool_score": {"passed": True},
        "final_state_score": {"passed": True},
        "result": {"status": "completed", "reply": "**100**"},
    }
    passing_report = {
        "score": {"passed": True},
        "tool_score": {"passed": True},
        "final_state_score": {"passed": True},
        "result": {"status": "completed"},
    }
    crash_report = {
        "result": {"status": "failed", "error": "could not start external Agent"},
    }

    assert classify_run("completed", passing_report) == "passed"
    assert classify_run("failed", timeout_report) == "timeout"
    assert classify_run("completed", wrong_report) == "incorrect"
    assert classify_run("failed", crash_report) == "error"
    assert classify_run("failed", {}) == "error"
