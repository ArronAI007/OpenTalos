from __future__ import annotations

from pathlib import Path

import pytest

from agenteval.benchmarks import (
    BenchmarkCatalog,
    STANDARD_BENCHMARKS,
    _jsonl_lines,
)
from agenteval.domain import EvalTask


AGENT_BENCHMARKS = {
    "gaia",
    "swe-bench",
    "terminal-bench",
    "terminal-bench-science",
    "swe-sweep",
    "osworld-2.1",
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
    "thu-researchmath",
    "math-500",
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
    by_id = {item.id: item for item in STANDARD_BENCHMARKS}
    # Each benchmark declares its own official score aggregation.
    assert by_id["terminal-bench"].score_rule == "task_ratio"
    assert by_id["terminal-bench-science"].score_rule == "task_ratio"
    assert by_id["osworld-2.1"].score_rule == "task_ratio"
    assert by_id["swe-sweep"].score_rule == "micro_average"
    assert by_id["thu-researchmath"].score_rule == "accuracy"
    assert by_id["math-500"].score_rule == "accuracy"
    assert by_id["humaneval"].score_rule == "pass_at_k"
    assert by_id["humaneval"].metric == "pass@k"
    assert by_id["mmlu"].score_method.startswith("5-shot")
    assert by_id["swe-sweep"].metric == "Bug resolved"
    assert by_id["osworld-2.1"].metric == "Success rate"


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


def test_unicode_line_separators_do_not_split_jsonl_records(
    tmp_path: Path,
) -> None:
    """MMLU row #6986 contains U+0085; JSON allows it raw but splitlines() does not."""
    task = EvalTask.model_validate(
        {
            "id": "mmlu-test-6986",
            "name": "MMLU · NEL",
            "turns": [{"content": "Functional structures create\x85\n\nA. one\nB. two"}],
            "expected_answer": {"mode": "choice", "answer": "A", "choices": ["one", "two"]},
        }
    )
    catalog = BenchmarkCatalog(tmp_path)
    assert catalog.install_tasks("mmlu", [task]) == 1

    text = catalog.tasks_path("mmlu").read_text(encoding="utf-8")
    assert len(text.splitlines()) == 1
    assert len(_jsonl_lines(text)) == 1

    loaded = catalog.load_tasks("mmlu")
    assert len(loaded) == 1
    assert "\x85" in loaded[0].turns[0].content
    listing = next(item for item in catalog.list() if item.id == "mmlu")
    assert listing.task_count == 1


def test_legacy_jsonl_with_raw_separator_still_loads(tmp_path: Path) -> None:
    """Files written before escaping existed must keep working."""
    legacy = (
        '{"schema_version":1,"id":"mmlu-test-1","name":"MMLU · legacy",'
        '"turns":[{"content":"a\x85b"}]}\n'
    )
    directory = tmp_path / "benchmarks" / "mmlu"
    directory.mkdir(parents=True)
    (directory / "tasks.jsonl").write_text(legacy, encoding="utf-8")

    catalog = BenchmarkCatalog(tmp_path)
    loaded = catalog.load_tasks("mmlu")
    assert [task.id for task in loaded] == ["mmlu-test-1"]
    assert loaded[0].turns[0].content == "a\x85b"
    listing = next(item for item in catalog.list() if item.id == "mmlu")
    assert listing.task_count == 1


def test_task_count_is_cached_until_the_task_file_changes(tmp_path: Path) -> None:
    catalog = BenchmarkCatalog(tmp_path)
    catalog.install_tasks("mmlu", [_task("mmlu-1")])
    first = next(item for item in catalog.list() if item.id == "mmlu")
    assert first.task_count == 1
    assert list(catalog._count_cache.values()) == [1]

    # Changing the file invalidates the cached count (mtime/size key).
    import time

    time.sleep(0.01)
    catalog.install_tasks("mmlu", [_task("mmlu-1"), _task("mmlu-2")])
    second = next(item for item in catalog.list() if item.id == "mmlu")
    assert second.task_count == 2
