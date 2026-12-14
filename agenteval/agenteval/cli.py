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
from .datasets import import_benchmark_payload
from .domain import EvaluationTarget, load_task
from .llm_runner import LlmRunner
from .runner import EvalRunner, write_report
from .targets import LlmConfigError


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
    run.add_argument(
        "--target-kind",
        choices=["opentalos", "llm"],
        default="opentalos",
        help="evaluate through OpenTalos or call a pure LLM endpoint",
    )
    run.add_argument("--model", help="model name for --target-kind llm")
    run.add_argument(
        "--provider",
        choices=["openai-compatible", "anthropic"],
        default=None,
        help="wire protocol for --target-kind llm",
    )
    run.add_argument("--model-base-url", help="endpoint override for the LLM target")
    run.add_argument(
        "--api-key-env",
        help="env var holding the LLM API key (default MODEL_API_KEY / provider key)",
    )
    run.add_argument("--temperature", type=float, default=None)
    run.add_argument("--max-tokens", type=int, default=None)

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
    benchmark_import = benchmark_commands.add_parser(
        "import-file",
        help="import an official dataset file (rows JSON/JSONL or EvalTask JSONL)",
    )
    benchmark_import.add_argument("--benchmark", required=True)
    benchmark_import.add_argument("--file", required=True, type=Path)
    benchmark_import.add_argument(
        "--data-dir",
        type=Path,
        default=Path(
            os.environ.get("OPENTALOS_EVAL_DATA_DIR", ".data/agent-eval")
        ),
    )
    return parser


async def _run(
    task_path: Path,
    base_url: str,
    output_dir: Path,
    *,
    target: EvaluationTarget | None = None,
) -> int:
    task = load_task(task_path)
    if target is not None:
        try:
            run = await LlmRunner(target).run(task)
        except LlmConfigError as error:
            print(f"LLM target error: {error}", file=sys.stderr)
            return 2
    else:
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
                "target_kind": run.manifest.target_kind,
                "model": run.manifest.model_name,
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


def _llm_target(args: argparse.Namespace) -> EvaluationTarget:
    if not args.model:
        raise SystemExit("--target-kind llm requires --model")
    return EvaluationTarget(
        kind="llm",
        target_id=args.model,
        label=args.model,
        provider=args.provider,
        model=args.model,
        base_url=args.model_base_url,
        api_key_env=args.api_key_env,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
    )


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
        target = _llm_target(args) if args.target_kind == "llm" else None
        return asyncio.run(
            _run(args.task, args.base_url, args.output_dir, target=target)
        )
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
        if args.benchmark_command == "import-file":
            try:
                payload = args.file.read_bytes()
                count = import_benchmark_payload(catalog, args.benchmark, payload)
            except (OSError, ValueError) as error:
                print(f"import failed: {error}", file=sys.stderr)
                return 1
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
