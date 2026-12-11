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
