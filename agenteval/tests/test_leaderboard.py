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
    assert leaderboard[1]["failed"] == 1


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
