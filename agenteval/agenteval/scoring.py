"""Per-benchmark official score rules: one 0-100 "分数" per target.

Industry leaderboards do not report one generic pass rate: each benchmark has
its own official aggregation. This module turns either per-task official
verdicts or an already-aggregated score into the single 0-100 number the
leaderboard shows:

``accuracy`` / ``task_ratio``
    Unweighted mean of per-task pass ratios (Terminal-Bench, Terminal-Bench-
    Science, OSWorld, and the deterministic LLM suites). Repeated entries for
    one task (multiple trials) are averaged first — mean@N.

``micro_average``
    Weighted by each task's bug count (SWE-sweep):
    ``Σ bugs_resolved / Σ bugs_total × 100``. A trial may supply
    ``bugs_resolved`` directly or a 0-1 ``score`` fraction times ``bugs_total``.

``reported``
    An official score already aggregated by the benchmark's own harness, with
    its sample count (e.g. the number in a published leaderboard table).
"""

from __future__ import annotations

from typing import Any, Literal

ScoreRule = Literal["accuracy", "task_ratio", "micro_average"]


def _as_ratio(value: Any, *, label: str) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        ratio = float(value)
        if 0.0 <= ratio <= 1.0:
            return ratio
        if 0.0 <= ratio <= 100.0:
            # Tolerate percentages arriving in a 0-100 field.
            return ratio / 100.0
    raise ValueError(f"{label} must be a 0-1 ratio or bool, got {value!r}")


def _group_tasks(tasks: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for index, task in enumerate(tasks):
        if not isinstance(task, dict):
            raise ValueError(f"第 {index + 1} 条任务结果不是对象")
        task_id = str(task.get("task_id") or "").strip()
        if not task_id:
            raise ValueError(f"第 {index + 1} 条任务结果缺少 task_id")
        grouped.setdefault(task_id, []).append(task)
    return grouped


def compute_official_score(
    *,
    rule: str,
    tasks: list[dict[str, Any]] | None = None,
    score: float | None = None,
    samples: int | None = None,
) -> dict[str, Any]:
    """Validate and aggregate official results into ``{score, samples, method, details}``."""
    if tasks:
        grouped = _group_tasks(tasks)
        if rule == "micro_average":
            total_bugs = 0
            resolved_bugs = 0.0
            for task_id, trials in grouped.items():
                totals: set[int] = set()
                resolved_values: list[float] = []
                for trial in trials:
                    raw_total = trial.get("bugs_total")
                    if not isinstance(raw_total, int) or raw_total < 1:
                        raise ValueError(
                            f"任务 {task_id} 缺少有效的 bugs_total（SWE-sweep 按 bug 数微平均）"
                        )
                    totals.add(raw_total)
                    raw_resolved = trial.get("bugs_resolved")
                    if raw_resolved is None:
                        raw_resolved = trial.get("score")
                        if raw_resolved is not None:
                            raw_resolved = _as_ratio(
                                raw_resolved, label=f"任务 {task_id} 的 score"
                            ) * raw_total
                    if (
                        not isinstance(raw_resolved, (int, float))
                        or isinstance(raw_resolved, bool)
                        or raw_resolved < 0
                        or raw_resolved > raw_total
                    ):
                        raise ValueError(
                            f"任务 {task_id} 的 bugs_resolved 必须在 0..{raw_total} 之间"
                        )
                    resolved_values.append(float(raw_resolved))
                if len(totals) != 1:
                    raise ValueError(f"任务 {task_id} 的多次运行 bugs_total 不一致")
                total = totals.pop()
                total_bugs += total
                resolved_bugs += sum(resolved_values) / len(resolved_values)
            if total_bugs <= 0:
                raise ValueError("没有可计分的 bug 总数")
            score_value = round(resolved_bugs / total_bugs * 100, 2)
            return {
                "score": score_value,
                "samples": total_bugs,
                "method": "micro_average",
                "details": {
                    "tasks": len(grouped),
                    "bugs_total": total_bugs,
                    "bugs_resolved": round(resolved_bugs, 2),
                },
            }
        # accuracy / task_ratio: mean of per-task mean ratios
        task_means: list[float] = []
        for task_id, trials in grouped.items():
            ratios = [
                _as_ratio(trial.get("score"), label=f"任务 {task_id} 的 score")
                for trial in trials
            ]
            task_means.append(sum(ratios) / len(ratios))
        if not task_means:
            raise ValueError("没有可计分的任务结果")
        score_value = round(sum(task_means) / len(task_means) * 100, 2)
        trials = max(len(value) for value in grouped.values())
        return {
            "score": score_value,
            "samples": len(task_means),
            "method": rule if rule in {"accuracy", "task_ratio"} else "task_ratio",
            "details": {
                "tasks": len(task_means),
                "trials": trials,
                "passed": round(sum(task_means) * len(task_means), 2)
                if all(value in (0.0, 1.0) for value in task_means)
                else None,
            },
        }
    if score is not None:
        value = float(score)
        if not 0.0 <= value <= 100.0:
            raise ValueError("score 必须在 0 到 100 之间")
        if samples is None or samples < 1:
            raise ValueError("只提供聚合 score 时必须给出 samples（样本数）")
        return {
            "score": round(value, 2),
            "samples": int(samples),
            "method": "reported",
            "details": {},
        }
    raise ValueError("请提供 tasks（逐任务官方结果）或 score + samples（官方汇总分）")


__all__ = ["ScoreRule", "compute_official_score"]
