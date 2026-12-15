from __future__ import annotations

from agenteval.leaderboard import build_leaderboard


def _run(
    task_id: str,
    target_id: str,
    *,
    passed: bool,
    created_at: str,
    latency_ms: int = 100,
    total_tokens: int = 10,
) -> dict:
    return {
        "task_id": task_id,
        "status": "completed" if passed else "failed",
        "created_at": created_at,
        "ended_at": created_at,
        "target": {
            "kind": "external" if target_id != "opentalos" else "opentalos",
            "target_id": target_id,
            "label": target_id,
            "agent_id": target_id,
        },
        "result": (
            {
                "score": {"passed": passed},
                "tool_score": {"passed": passed},
                "final_state_score": {"passed": passed},
                "result": {
                    "latency_ms": latency_ms,
                    "usage": {"total_tokens": total_tokens},
                },
            }
            if passed
            else {"score": {"passed": False}}
        ),
    }


def test_leaderboard_uses_latest_result_per_agent_and_task() -> None:
    rows = [
        _run("t1", "opentalos", passed=True, created_at="2026-12-11T02:00:00"),
        _run("t1", "opentalos", passed=False, created_at="2026-12-11T01:00:00"),
        _run("t1", "codex", passed=False, created_at="2026-12-11T02:00:00"),
        _run("t2", "opentalos", passed=True, created_at="2026-12-11T02:00:00"),
    ]

    leaderboard = build_leaderboard(rows)

    assert [item["target"]["label"] for item in leaderboard] == [
        "opentalos",
        "codex",
    ]
    assert leaderboard[0]["runs"] == 2
    assert leaderboard[0]["passed"] == 2
    assert leaderboard[0]["pass_rate"] == 1.0
    assert leaderboard[0]["score"] == 100.0
    assert leaderboard[1]["failed"] == 1
    assert leaderboard[1]["score"] == 0.0


def _timeout_run(task_id: str, target_id: str, *, created_at: str) -> dict:
    return {
        "task_id": task_id,
        "status": "completed",
        "created_at": created_at,
        "ended_at": created_at,
        "target": {
            "kind": "external",
            "target_id": target_id,
            "label": target_id,
            "agent_id": target_id,
        },
        "result": {
            "score": {"passed": False},
            "tool_score": {"passed": True},
            "final_state_score": {"passed": True},
            "result": {
                "status": "failed",
                "timed_out": True,
                "error": "external Agent exceeded 300s",
                "latency_ms": 300_500,
            },
        },
    }


def _wrong_run(task_id: str, target_id: str, *, created_at: str) -> dict:
    return {
        "task_id": task_id,
        "status": "completed",
        "created_at": created_at,
        "ended_at": created_at,
        "target": {
            "kind": "external",
            "target_id": target_id,
            "label": target_id,
            "agent_id": target_id,
        },
        "result": {
            "score": {"passed": False, "missing": ["3"]},
            "tool_score": {"passed": True},
            "final_state_score": {"passed": True},
            "result": {"status": "completed", "reply": "**100**", "latency_ms": 45_000},
        },
    }


def test_leaderboard_separates_timeouts_from_wrong_answers() -> None:
    rows = [
        _wrong_run("t1", "pi", created_at="2026-12-12T01:00:00"),
        _timeout_run("t2", "pi", created_at="2026-12-12T01:00:00"),
        _timeout_run("t3", "pi", created_at="2026-12-12T01:00:00"),
    ]

    entry = build_leaderboard(rows)[0]

    assert entry["runs"] == 3
    assert entry["passed"] == 0
    assert entry["failed"] == 3
    assert entry["timeouts"] == 2
    assert entry["incorrect"] == 1
    assert entry["errors"] == 0
    assert entry["timeout_rate"] == round(2 / 3, 4)
    assert entry["score"] == 0.0


def test_leaderboard_records_execution_runs_without_a_pass_rate() -> None:
    record_run = {
        "task_id": "swe-1",
        "status": "completed",
        "created_at": "2026-12-12T02:00:00",
        "ended_at": "2026-12-12T02:00:00",
        "target": {
            "kind": "external",
            "target_id": "pi",
            "label": "pi",
            "agent_id": "pi",
        },
        "result": {
            "manifest": {"scoring_mode": "record"},
            "score": {"passed": True},
            "tool_score": {"passed": True},
            "final_state_score": {"passed": True},
            "result": {"status": "completed", "latency_ms": 90_000},
        },
    }
    scored = _run("t1", "pi", passed=True, created_at="2026-12-12T01:00:00")

    entry = build_leaderboard([record_run, scored])[0]

    # The record-only run is counted as a run, but never graded.
    assert entry["runs"] == 2
    assert entry["scored"] == 1
    assert entry["passed"] == 1
    assert entry["failed"] == 0
    assert entry["recorded"] == 1
    assert entry["pass_rate"] == 1.0
    assert entry["score"] == 100.0


def test_leaderboard_survives_an_agent_with_only_record_runs() -> None:
    # SWE-bench style: every run is execution-type, so there is no pass rate to
    # divide by. The entry must still be listed instead of raising.
    runs = [
        {
            "task_id": f"swe-{index}",
            "status": "completed",
            "created_at": f"2026-12-13T21:1{index}:00",
            "ended_at": f"2026-12-13T21:1{index}:00",
            "target": {
                "kind": "external",
                "target_id": "pi",
                "label": "Pi",
                "agent_id": "pi",
            },
            "result": {
                "manifest": {"scoring_mode": "record"},
                "score": {"passed": False},
                "tool_score": {"passed": True},
                "final_state_score": {"passed": True},
                "result": {"status": "completed", "latency_ms": 30_000},
            },
        }
        for index in range(3)
    ]

    leaderboard = build_leaderboard(runs)

    assert len(leaderboard) == 1
    entry = leaderboard[0]
    assert entry["runs"] == 3
    assert entry["recorded"] == 3
    assert entry["scored"] == 0
    assert entry["failed"] == 0
    assert entry["pass_rate"] == 0.0
    assert entry["avg_latency_ms"] == 30_000.0

def test_leaderboard_score_is_an_industry_style_percentage() -> None:
    rows = [
        _run("t1", "model-a", passed=True, created_at="2026-12-12T01:00:00"),
        _run("t2", "model-a", passed=True, created_at="2026-12-12T01:00:00"),
        _run("t3", "model-a", passed=False, created_at="2026-12-12T01:00:00"),
    ]
    entry = build_leaderboard(rows)[0]
    assert entry["scored"] == 3
    assert entry["score"] == round(2 / 3 * 100, 2)
    assert entry["score"] == 66.67


def test_record_only_target_has_no_score() -> None:
    record_run = {
        "task_id": "swe-1",
        "status": "completed",
        "created_at": "2026-12-12T02:00:00",
        "ended_at": "2026-12-12T02:00:00",
        "target": {
            "kind": "external",
            "target_id": "pi",
            "label": "pi",
            "agent_id": "pi",
        },
        "result": {
            "manifest": {"scoring_mode": "record"},
            "result": {"status": "completed"},
        },
    }
    entry = build_leaderboard([record_run])[0]
    assert entry["scored"] == 0
    assert entry["score"] is None
