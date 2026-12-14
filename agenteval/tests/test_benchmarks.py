from __future__ import annotations

from pathlib import Path

import pytest

from agenteval.benchmarks import BenchmarkCatalog, STANDARD_BENCHMARKS
from agenteval.domain import EvalTask


AGENT_BENCHMARKS = {
    "gaia",
    "swe-bench",
    "terminal-bench",
    "bfcl",
    "tau-bench",
    "webarena",
    "visualwebarena",
    "osworld",
    "androidworld",
    "agentcompany",
    "agentdojo",
    "mle-bench",
}

LLM_BENCHMARKS = {
    "mmlu",
    "mmlu-pro",
    "gsm8k",
    "hellaswag",
    "arc-challenge",
    "truthfulqa",
    "winogrande",
    "humaneval",
}

EXPECTED_BENCHMARKS = AGENT_BENCHMARKS | LLM_BENCHMARKS


def _task(task_id: str = "benchmark-smoke") -> EvalTask:
    return EvalTask.model_validate(
        {
            "id": task_id,
            "name": task_id,
            "turns": [{"content": "complete the task"}],
        }
    )


def test_standard_catalog_is_complete_and_supports_both_targets() -> None:
    assert {item.id for item in STANDARD_BENCHMARKS} == EXPECTED_BENCHMARKS
    assert all(item.official_variants for item in STANDARD_BENCHMARKS)
    agent = [item for item in STANDARD_BENCHMARKS if item.id in AGENT_BENCHMARKS]
    llm = [item for item in STANDARD_BENCHMARKS if item.id in LLM_BENCHMARKS]
    assert all(item.target_kinds == ["opentalos", "external"] for item in agent)
    assert all(item.target_kinds == ["llm"] for item in llm)


def test_catalog_installs_and_tags_normalized_tasks(tmp_path: Path) -> None:
    catalog = BenchmarkCatalog(tmp_path)

    count = catalog.install_tasks("swe-bench", [_task()])
    listing = next(item for item in catalog.list() if item.id == "swe-bench")
    tasks = catalog.load_tasks("swe-bench")

    assert count == 1
    assert listing.installed is True
    assert listing.task_count == 1
    assert tasks[0].metadata["benchmark_id"] == "swe-bench"
    assert tasks[0].metadata["benchmark_name"] == "SWE-bench"


def test_catalog_rejects_task_declared_for_another_benchmark(
    tmp_path: Path,
) -> None:
    task = _task().model_copy(
        update={"metadata": {"benchmark_id": "gaia"}}
    )

    with pytest.raises(ValueError, match="expected swe-bench"):
        BenchmarkCatalog(tmp_path).install_tasks("swe-bench", [task])


def test_unknown_benchmark_is_not_invented(tmp_path: Path) -> None:
    with pytest.raises(KeyError):
        BenchmarkCatalog(tmp_path).get("not-a-standard-benchmark")
