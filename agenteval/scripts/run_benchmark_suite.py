"""Run a public benchmark through a normalized EvalTask adapter."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path

from agenteval.domain import EvalTask
from agenteval.service import EvaluationService, ServiceSettings


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--base-url", default="http://127.0.0.1:8400")
    parser.add_argument("--data-dir", type=Path, default=Path(".data/benchmark-eval"))
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--adapter-command")
    parser.add_argument("--tasks", type=Path, help="already normalized tasks.jsonl")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    tasks_path = args.tasks or _run_adapter(args)
    tasks = _load_tasks(tasks_path, limit=max(1, args.limit))
    report = asyncio.run(_run_tasks(tasks, args))
    report_path = args.output_dir / "benchmark-report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "suite": args.suite,
                "tasks": len(tasks),
                "passed": report["passed"],
                "report": str(report_path),
            },
            ensure_ascii=False,
        )
    )
    return 0 if report["passed"] else 1


def _run_adapter(args: argparse.Namespace) -> Path:
    command = args.adapter_command or os.environ.get("AGENTEVAL_BENCHMARK_COMMAND")
    if not command:
        raise SystemExit(
            "provide --adapter-command or set AGENTEVAL_BENCHMARK_COMMAND"
        )
    output = args.output_dir / "tasks.jsonl"
    invocation = [
        *shlex.split(command),
        "--output-dir",
        str(args.output_dir),
    ]
    if args.dataset is not None:
        invocation += ["--dataset", str(args.dataset)]
    invocation += ["--limit", str(args.limit)]
    subprocess.run(invocation, check=True)
    if not output.is_file():
        raise SystemExit("benchmark adapter did not write tasks.jsonl")
    return output


def _load_tasks(path: Path, *, limit: int) -> list[EvalTask]:
    tasks: list[EvalTask] = []
    seen: set[str] = set()
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        if not line.strip():
            continue
        try:
            task = EvalTask.model_validate_json(line)
        except ValueError as error:
            raise SystemExit(f"invalid task at {path}:{line_number}: {error}") from error
        if task.id in seen:
            raise SystemExit(f"duplicate task id in benchmark adapter: {task.id}")
        seen.add(task.id)
        tasks.append(task)
        if len(tasks) >= limit:
            break
    if not tasks:
        raise SystemExit("benchmark adapter produced no tasks")
    return tasks


async def _run_tasks(tasks: list[EvalTask], args: argparse.Namespace) -> dict:
    settings = ServiceSettings(
        base_url=args.base_url,
        data_dir=args.data_dir,
        max_concurrency=1,
    )
    service = EvaluationService(settings)
    results: list[dict] = []
    try:
        for task in tasks:
            try:
                service.store.create_task(task)
            except sqlite3.IntegrityError:
                pass
            created = service.create_run(task)
            run = await service.wait(created["id"])
            report = run.get("result")
            results.append(
                {
                    "task_id": task.id,
                    "task_name": task.name,
                    "status": run["status"],
                    "passed": bool(
                        report
                        and report.get("score", {}).get("passed")
                        and report.get("tool_score", {}).get("passed")
                        and report.get("final_state_score", {}).get("passed")
                    ),
                    "error": run.get("error"),
                    "report_path": run.get("report_path"),
                }
            )
    finally:
        await service.aclose()
    return {
        "suite": args.suite,
        "passed": all(item["passed"] for item in results),
        "results": results,
    }


if __name__ == "__main__":
    sys.exit(main())
