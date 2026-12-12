"""Official / primary dataset sources for the standard benchmark catalog.

Only two access modes are offered, and both are honest about what the service
can actually measure:

``scored``
    The public data carries a final answer, so the deterministic reply scorer
    decides pass/fail (GAIA).

``record``
    The public data carries a real task, but grading needs that benchmark's own
    harness (patches + test suites, containers, emulators). The service imports
    the tasks and records how an agent ran, and the leaderboard keeps them out
    of the pass rate instead of inventing one.

Benchmarks without a public, machine-readable corpus stay manual: the catalog
keeps their official URL and the conversion hint, and the API refuses the
import with that explanation instead of shipping empty task sets.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import httpx

from .benchmarks import BenchmarkCatalog
from .domain import EvalTask
from .gaia import import_gaia_text_tasks

_ROWS_URL = "https://datasets-server.huggingface.co/rows"
_PAGE_SIZE = 100
_SWE_TIMEOUT_SECONDS = 1800.0

DatasetMode = Literal["scored", "record"]


@dataclass(frozen=True)
class DatasetSource:
    """One downloadable public corpus."""

    benchmark_id: str
    label: str
    dataset: str
    splits: tuple[str, ...]
    mode: DatasetMode
    license: str
    note: str


DATASET_SOURCES: dict[str, DatasetSource] = {
    "gaia": DatasetSource(
        benchmark_id="gaia",
        label="GAIA 2023 · 纯文本子集（validation + test）",
        dataset="sayan1101/gaia_filtered_text_only",
        splits=("validation", "test"),
        mode="scored",
        license="CC BY 4.0 (GAIA 数据集许可)",
        note=(
            "官方 gaia-benchmark/GAIA 需要在 Hugging Face 上接受条款，这里使用"
            "公开纯文本镜像；图片/附件类任务不在其中。答案精确匹配计分。"
        ),
    ),
    "swe-bench": DatasetSource(
        benchmark_id="swe-bench",
        label="SWE-bench Verified（官方 test 划分，500 例）",
        dataset="SWE-bench/SWE-bench_Verified",
        splits=("test",),
        mode="record",
        license="MIT（SWE-bench 仓库）",
        note=(
            "实例来自官方 SWE-bench Verified；通过率需官方 harness 跑 FAIL_TO_PASS"
            " 测试，本服务只记录运行（耗时/回复/工具轨迹），不计入通过率。"
        ),
    ),
}


@dataclass(frozen=True)
class DatasetImport:
    benchmark_id: str
    dataset: str
    mode: DatasetMode
    task_count: int
    splits: dict[str, int]
    note: str


def dataset_source(benchmark_id: str) -> DatasetSource | None:
    return DATASET_SOURCES.get(benchmark_id)


async def _fetch_rows(
    client: httpx.AsyncClient,
    dataset: str,
    split: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    total: int | None = None
    while total is None or offset < total:
        response = await client.get(
            _ROWS_URL,
            params={
                "dataset": dataset,
                "config": "default",
                "split": split,
                "offset": offset,
                "length": _PAGE_SIZE,
            },
        )
        response.raise_for_status()
        payload = response.json()
        if total is None:
            total = int(payload.get("num_rows_total") or 0)
        page = payload.get("rows") or []
        if not page:
            break
        rows.extend(item.get("row") or {} for item in page)
        offset += len(page)
    return rows


def _swe_task(split: str, row: dict[str, Any]) -> EvalTask | None:
    instance_id = str(row.get("instance_id") or "").strip()
    problem = str(row.get("problem_statement") or "").strip()
    repo = str(row.get("repo") or "").strip()
    base_commit = str(row.get("base_commit") or "").strip()
    if not instance_id or not problem:
        return None
    header = f"Repository: {repo} @ {base_commit}" if repo else ""
    content = f"{header}\n\n{problem}".strip()
    fail_to_pass = row.get("FAIL_TO_PASS")
    return EvalTask.model_validate(
        {
            "schema_version": 1,
            "id": f"swe-bench-{instance_id}",
            "name": f"SWE-bench · {repo or 'repo'} · {instance_id}",
            "description": "SWE-bench Verified instance (record-only in this service)",
            "turns": [{"content": content}],
            "timeout_seconds": _SWE_TIMEOUT_SECONDS,
            "expected_reply": {"contains": [], "not_contains": []},
            "expected_tools": {
                "required_tools": [],
                "forbidden_tools": [],
                "max_calls": None,
                "max_failures": None,
            },
            "metadata": {
                "source": "hf:SWE-bench/SWE-bench_Verified",
                "benchmark_id": "swe-bench",
                "split": split,
                "scoring_mode": "record",
                "instance_id": instance_id,
                "repo": repo,
                "base_commit": base_commit,
                "environment_setup_commit": str(
                    row.get("environment_setup_commit") or ""
                ),
                "version": str(row.get("version") or ""),
                "fail_to_pass": fail_to_pass if isinstance(fail_to_pass, list) else [],
            },
        }
    )


async def import_benchmark_dataset(
    catalog: BenchmarkCatalog,
    benchmark_id: str,
) -> DatasetImport:
    """Download the public dataset of one benchmark from its primary source."""
    source = dataset_source(benchmark_id)
    if source is None:
        raise KeyError(benchmark_id)
    if benchmark_id == "gaia":
        counts = await import_gaia_text_tasks(catalog, split="all")
        return DatasetImport(
            benchmark_id=benchmark_id,
            dataset=source.dataset,
            mode=source.mode,
            task_count=sum(counts.values()),
            splits=counts,
            note=source.note,
        )
    tasks: list[EvalTask] = []
    counts: dict[str, int] = {}
    async with httpx.AsyncClient(timeout=120) as client:
        for split in source.splits:
            imported = 0
            for row in await _fetch_rows(client, source.dataset, split):
                task = _swe_task(split, row)
                if task is not None:
                    tasks.append(task)
                    imported += 1
            counts[split] = imported
    if not tasks:
        raise ValueError(f"{source.dataset} returned no tasks")
    catalog.install_tasks(benchmark_id, tasks)
    return DatasetImport(
        benchmark_id=benchmark_id,
        dataset=source.dataset,
        mode=source.mode,
        task_count=len(tasks),
        splits=counts,
        note=source.note,
    )
