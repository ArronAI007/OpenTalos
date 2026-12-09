"""Command-line entry point for the first OpenTalos evaluation slice."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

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
                "passed": run.score.passed,
                "session_id": run.result.session_id,
                "latency_ms": run.result.latency_ms,
                "tokens": run.result.usage.get("total_tokens"),
                "error": run.result.error,
            },
            ensure_ascii=False,
        )
    )
    return 0 if run.score.passed else 1


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "validate":
        print(load_task(args.task).model_dump_json(indent=2))
        return 0
    if args.command == "run":
        return asyncio.run(_run(args.task, args.base_url, args.output_dir))
    return 2


if __name__ == "__main__":
    sys.exit(main())
