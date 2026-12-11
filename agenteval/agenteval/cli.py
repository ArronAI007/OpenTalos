"""Command-line entry point for the first OpenTalos evaluation slice."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from .benchmarks import BenchmarkCatalog
from .client import OpenTalosClient
from .domain import load_task
from .runner import EvalRunner, write_report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="opentalos-eval")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="validate and print one task")
    validate.add_argument("--task", required=True, type=Path)

    run = subparsers.add_parser("run", help="run one task against OpenTalos")
    run.add_argument("--task", required=True, type=Path)
    run.add_argument(
        "--base-url",
        default=os.environ.get("OPENTALOS_BASE_URL", "http://127.0.0.1:8400"),
    )
    run.add_argument(
        "--output-dir",
        type=Path,
        default=Path(
            os.environ.get("OPENTALOS_EVAL_DATA_DIR", ".data/agent-eval")
        ),
    )

    inspect_run = subparsers.add_parser(
        "inspect-run",
        help="run one task through the Inspect AI adapter",
    )
    inspect_run.add_argument("--task", required=True, type=Path)
    inspect_run.add_argument(
        "--base-url",
        default=os.environ.get("OPENTALOS_BASE_URL", "http://127.0.0.1:8400"),
    )
    inspect_run.add_argument("--log-dir", type=Path)
    inspect_run.add_argument("--display", default="none")

    benchmarks = subparsers.add_parser(
        "benchmarks",
        help="list or install standardized benchmark task sets",
    )
    benchmark_commands = benchmarks.add_subparsers(
        dest="benchmark_command",
        required=True,
    )
    benchmark_list = benchmark_commands.add_parser("list")
    benchmark_list.add_argument(
        "--data-dir",
        type=Path,
        default=Path(
            os.environ.get("OPENTALOS_EVAL_DATA_DIR", ".data/agent-eval")
        ),
    )
    benchmark_install = benchmark_commands.add_parser("install")
    benchmark_install.add_argument("--benchmark", required=True)
    benchmark_install.add_argument("--dataset", required=True, type=Path)
    benchmark_install.add_argument(
        "--data-dir",
        type=Path,
        default=Path(
            os.environ.get("OPENTALOS_EVAL_DATA_DIR", ".data/agent-eval")
        ),
    )
    return parser


async def _run(task_path: Path, base_url: str, output_dir: Path) -> int:
    task = load_task(task_path)
    async with OpenTalosClient(base_url) as client:
        run = await EvalRunner(client).run(task)
    path = write_report(run, output_dir)
    print(
        json.dumps(
            {
                "report": str(path),
                "run_id": run.manifest.run_id,
                "task_id": run.manifest.task_id,
                "status": run.result.status,
                "passed": run.passed,
                "tool_calls": run.tool_score.call_count,
                "tool_failures": run.tool_score.failure_count,
                "session_id": run.result.session_id,
                "latency_ms": run.result.latency_ms,
                "tokens": run.result.usage.get("total_tokens"),
                "error": run.result.error,
            },
            ensure_ascii=False,
        )
    )
    return 0 if run.passed else 1


def _run_inspect(
    task_path: Path,
    base_url: str,
    log_dir: Path | None,
    display: str,
) -> int:
    from .inspect_adapter import inspect_available, run_inspect_eval

    if not inspect_available():
        print(
            "Inspect AI is not installed; run `uv sync --extra inspect`.",
            file=sys.stderr,
        )
        return 2
    logs = run_inspect_eval(
        load_task(task_path),
        base_url=base_url,
        log_dir=log_dir,
        display=display,
    )
    print(
        json.dumps(
            {
                "logs": len(logs),
                "statuses": [getattr(log, "status", "unknown") for log in logs],
                "passed": _inspect_passed(logs),
                "locations": [getattr(log, "location", None) for log in logs],
            }
        )
    )
    return 0 if _inspect_passed(logs) else 1


def _inspect_passed(logs: list[object]) -> bool:
    if not logs or any(getattr(log, "status", None) != "success" for log in logs):
        return False
    for log in logs:
        samples = getattr(log, "samples", None) or []
        if not samples:
            return False
        for sample in samples:
            scores = getattr(sample, "scores", None) or {}
            if not scores or any(score.value != 1 for score in scores.values()):
                return False
    return True


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "validate":
        print(load_task(args.task).model_dump_json(indent=2))
        return 0
    if args.command == "run":
        return asyncio.run(_run(args.task, args.base_url, args.output_dir))
    if args.command == "inspect-run":
        return _run_inspect(args.task, args.base_url, args.log_dir, args.display)
    if args.command == "benchmarks":
        catalog = BenchmarkCatalog(args.data_dir)
        if args.benchmark_command == "list":
            print(
                json.dumps(
                    [item.model_dump(mode="json") for item in catalog.list()],
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        if args.benchmark_command == "install":
            count = catalog.install_jsonl(args.benchmark, args.dataset)
            print(
                json.dumps(
                    {
                        "benchmark": args.benchmark,
                        "task_count": count,
                        "tasks_path": str(catalog.tasks_path(args.benchmark)),
                    },
                    ensure_ascii=False,
                )
            )
            return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
