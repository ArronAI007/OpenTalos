"""Aggregate latest benchmark results into an agent leaderboard."""

from __future__ import annotations

import math
from typing import Any

from .policy import classify_run


def pass_at_k_estimate(n: int, c: int, k: int) -> float:
    """Unbiased pass@k estimator: 1 - C(n-c, k) / C(n, k)."""
    if n <= 0 or k <= 0:
        return 0.0
    if c <= 0:
        return 0.0
    if n - c < k:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def build_leaderboard(
    runs: list[dict[str, Any]], *, score_rule: str = "accuracy"
) -> list[dict[str, Any]]:
    if score_rule == "pass_at_k":
        return _build_pass_at_k_leaderboard(runs)
    latest: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for run in sorted(
        runs,
        key=lambda item: str(item.get("created_at") or ""),
        reverse=True,
    ):
        target = run.get("target")
        if not isinstance(target, dict):
            target = {}
        key = (
            str(target.get("kind") or "opentalos"),
            str(target.get("target_id") or "opentalos"),
            str(target.get("agent_id") or ""),
            str(run["task_id"]),
        )
        latest.setdefault(key, run)

    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    for (kind, target_id, agent_id, _task_id), run in latest.items():
        target = run.get("target")
        if not isinstance(target, dict):
            target = {}
        group_key = (kind, target_id, agent_id)
        group = groups.setdefault(
            group_key,
            {
                "rank": 0,
                "target": {
                    "kind": kind,
                    "target_id": target_id,
                    "label": target.get("label"),
                    "agent_id": agent_id or None,
                },
                "runs": 0,
                #: 参与评分的运行数（= passed + failed）；recorded 不计入
                "scored": 0,
                "passed": 0,
                "failed": 0,
                "recorded": 0,
                "timeouts": 0,
                "incorrect": 0,
                "errors": 0,
                "pass_rate": 0.0,
                # Industry-style score: 0-100 points, None when no scored run.
                "score": None,
                "timeout_rate": 0.0,
                "avg_latency_ms": 0.0,
                "total_tokens": 0,
                "last_run_at": None,
                "_latency_total": 0,
            },
        )
        report = run.get("result")
        kind = classify_run(str(run.get("status") or ""), report)
        group["runs"] += 1
        if kind == "recorded":
            # Execution-type benchmark: counted as a run, never graded by us.
            group["recorded"] += 1
            latency = _latency_ms(report)
            group["_latency_total"] += latency
            group["total_tokens"] += _total_tokens(report)
            ended_at = run.get("ended_at") or run.get("created_at")
            if ended_at and (
                group["last_run_at"] is None or ended_at > group["last_run_at"]
            ):
                group["last_run_at"] = ended_at
            continue
        group["scored"] += 1
        if kind == "passed":
            group["passed"] += 1
        else:
            group["failed"] += 1
            if kind == "timeout":
                group["timeouts"] += 1
            elif kind == "error":
                group["errors"] += 1
            else:
                group["incorrect"] += 1
        latency = _latency_ms(report)
        group["_latency_total"] += latency
        group["total_tokens"] += _total_tokens(report)
        ended_at = run.get("ended_at") or run.get("created_at")
        if ended_at and (
            group["last_run_at"] is None or ended_at > group["last_run_at"]
        ):
            group["last_run_at"] = ended_at

    def pass_rate(item: dict[str, Any]) -> float:
        # 纯记录型 Agent 没有可评分运行：通过率按 0 处理，而不是除零。
        scored = item["scored"]
        return item["passed"] / scored if scored else 0.0

    ordered = sorted(
        groups.values(),
        key=lambda item: (
            -pass_rate(item),
            item["_latency_total"] / item["runs"] if item["runs"] else 0.0,
            str(item["target"]["label"] or item["target"]["target_id"]),
        ),
    )
    for rank, item in enumerate(ordered, start=1):
        item["rank"] = rank
        rate = pass_rate(item)
        item["pass_rate"] = round(rate, 4)
        item["score"] = round(rate * 100, 2) if item["scored"] else None
        item["timeout_rate"] = (
            round(item["timeouts"] / item["scored"], 4) if item["scored"] else 0.0
        )
        item["avg_latency_ms"] = round(
            item["_latency_total"] / item["runs"] if item["runs"] else 0.0,
            1,
        )
        item.pop("_latency_total", None)
    return ordered


def _build_pass_at_k_leaderboard(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate multi-trial runs with the unbiased pass@k estimator.

    For each target and task the latest batch (same ``batch_id``) is used: with
    n trials and c passed, task pass@k = 1 - C(n-c, k)/C(n, k); the benchmark
    score is the mean task pass@k × 100. ``passed``/``failed`` count tasks that
    solved all trials vs not; ``avg_latency_ms`` / ``total_tokens`` aggregate
    over the considered runs.
    """
    by_target_task: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for run in sorted(
        runs,
        key=lambda item: str(item.get("created_at") or ""),
        reverse=True,
    ):
        target = run.get("target") if isinstance(run.get("target"), dict) else {}
        key = (
            str(target.get("kind") or "opentalos"),
            str(target.get("target_id") or "opentalos"),
            str(target.get("agent_id") or ""),
            str(run["task_id"]),
        )
        by_target_task.setdefault(key, []).append(run)

    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    for (kind, target_id, agent_id, _task_id), task_runs in by_target_task.items():
        # Latest batch for this task: runs came newest-first.
        latest = task_runs[0]
        batch_id = latest.get("batch_id")
        if batch_id:
            trials = [run for run in task_runs if run.get("batch_id") == batch_id]
        else:
            trials = [latest]
        trials = list(reversed(trials))  # created_at ascending
        n = max(
            len(trials),
            max(int(run.get("trial_total") or 1) for run in trials),
        )
        k = max(int(run.get("pass_k") or 1) for run in trials)
        k = max(1, min(k, n))
        passed_trials = 0
        for run in trials:
            report = run.get("result")
            if classify_run(str(run.get("status") or ""), report) == "passed":
                passed_trials += 1
        task_value = pass_at_k_estimate(n, passed_trials, k)
        group = groups.setdefault(
            (kind, target_id, agent_id),
            {
                "rank": 0,
                "target": {
                    "kind": kind,
                    "target_id": target_id,
                    "label": (latest.get("target") or {}).get("label")
                    if isinstance(latest.get("target"), dict)
                    else None,
                    "agent_id": agent_id or None,
                },
                "runs": 0,
                "scored": 0,
                "passed": 0,
                "failed": 0,
                "recorded": 0,
                "timeouts": 0,
                "incorrect": 0,
                "errors": 0,
                "score": 0.0,
                "pass_rate": 0.0,
                "pass_k": k,
                "trials_per_task": n,
                "timeout_rate": 0.0,
                "avg_latency_ms": 0.0,
                "total_tokens": 0,
                "last_run_at": None,
                "_task_values": [],
                "_latency_total": 0,
                "_latency_samples": 0,
                "_tokens_total": 0,
            },
        )
        group["scored"] += 1
        group["_task_values"].append(task_value)
        if task_value >= 1.0 - 1e-9:
            group["passed"] += 1
        else:
            group["failed"] += 1
        for run in trials:
            group["runs"] += 1
            report = run.get("result")
            outcome = classify_run(str(run.get("status") or ""), report)
            if outcome == "timeout":
                group["timeouts"] += 1
            elif outcome == "error":
                group["errors"] += 1
            elif outcome == "incorrect":
                group["incorrect"] += 1
            latency = _latency_ms(report)
            if latency:
                group["_latency_total"] += latency
                group["_latency_samples"] += 1
            group["_tokens_total"] += _total_tokens(report)
            ended_at = run.get("ended_at") or run.get("created_at")
            if ended_at and (
                group["last_run_at"] is None or ended_at > group["last_run_at"]
            ):
                group["last_run_at"] = ended_at

    ordered = sorted(
        groups.values(),
        key=lambda item: (
            -(
                sum(item["_task_values"]) / len(item["_task_values"])
                if item["_task_values"]
                else 0.0
            ),
            item["_latency_total"] / item["_latency_samples"]
            if item["_latency_samples"]
            else 0.0,
            str(item["target"]["label"] or item["target"]["target_id"]),
        ),
    )
    for rank, item in enumerate(ordered, start=1):
        values = item.pop("_task_values")
        scored = item["scored"]
        rate = sum(values) / len(values) if values else 0.0
        item["rank"] = rank
        item["score"] = round(rate * 100, 2) if scored else None
        item["pass_rate"] = round(rate, 4)
        item["timeout_rate"] = (
            round(item["timeouts"] / item["runs"], 4) if item["runs"] else 0.0
        )
        item["avg_latency_ms"] = (
            round(item.pop("_latency_total") / item["_latency_samples"], 1)
            if item["_latency_samples"]
            else None
        )
        item.pop("_latency_samples", None)
        item["total_tokens"] = item.pop("_tokens_total")
    return ordered


def official_entry(record: dict[str, Any], *, metric: str | None = None) -> dict[str, Any]:
    """Convert one stored official score record into a leaderboard entry."""
    score = float(record.get("score") or 0.0)
    return {
        "rank": 0,
        "target": {
            "kind": "official",
            "target_id": str(record.get("target_id") or ""),
            "label": record.get("target_label") or record.get("target_id"),
            "agent_id": None,
        },
        "runs": 1,
        "scored": int(record.get("samples") or 0),
        "passed": None,
        "failed": None,
        "recorded": 0,
        "timeouts": 0,
        "incorrect": 0,
        "errors": 0,
        "pass_rate": round(score / 100.0, 4),
        "score": round(score, 2),
        "timeout_rate": 0.0,
        "avg_latency_ms": None,
        "total_tokens": None,
        "last_run_at": record.get("updated_at") or record.get("created_at"),
        "source": "official",
        "metric": record.get("metric") or metric,
        "metric_unit": "%",
        "official": {
            "target_id": record.get("target_id"),
            "agent": record.get("agent"),
            "harness": record.get("harness"),
            "source": record.get("source"),
            "method": record.get("method"),
            "samples": record.get("samples"),
            "details": record.get("details") or {},
        },
    }


def merge_official_scores(
    leaderboard: list[dict[str, Any]],
    records: list[dict[str, Any]],
    *,
    metric: str | None = None,
) -> list[dict[str, Any]]:
    """Merge official-score entries into a run leaderboard and re-rank by score."""
    combined: list[dict[str, Any]] = []
    for entry in leaderboard:
        entry.setdefault("source", "runs")
        combined.append(entry)
    combined.extend(official_entry(record, metric=metric) for record in records)

    def sort_key(item: dict[str, Any]) -> tuple[float, float, str]:
        score = item.get("score")
        score_value = -float(score) if isinstance(score, (int, float)) else 1e9
        latency = item.get("avg_latency_ms")
        latency_value = (
            float(latency) if isinstance(latency, (int, float)) else 1e9
        )
        target = item.get("target") if isinstance(item.get("target"), dict) else {}
        label = str(target.get("label") or target.get("target_id") or "")
        return (score_value, latency_value, label)

    ordered = sorted(combined, key=sort_key)
    for rank, item in enumerate(ordered, start=1):
        item["rank"] = rank
    return ordered


def _latency_ms(report: object) -> int:
    if not isinstance(report, dict):
        return 0
    result = report.get("result")
    if not isinstance(result, dict):
        return 0
    value = result.get("latency_ms")
    return int(value) if isinstance(value, (int, float)) else 0


def _total_tokens(report: object) -> int:
    if not isinstance(report, dict):
        return 0
    result = report.get("result")
    if not isinstance(result, dict):
        return 0
    usage = result.get("usage")
    if not isinstance(usage, dict):
        return 0
    value = usage.get("total_tokens")
    return int(value) if isinstance(value, (int, float)) else 0


def latest_target_runs(
    runs: list[dict[str, Any]],
    *,
    target_kind: str,
    target_id: str,
    agent_id: str | None = None,
) -> list[dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for run in sorted(
        runs,
        key=lambda item: str(item.get("created_at") or ""),
        reverse=True,
    ):
        target = run.get("target")
        if not isinstance(target, dict):
            target = {}
        if (
            str(target.get("kind") or "opentalos") != target_kind
            or str(target.get("target_id") or "opentalos") != target_id
            or (target.get("agent_id") or None) != (agent_id or None)
        ):
            continue
        latest.setdefault(str(run["task_id"]), run)
    return list(latest.values())
