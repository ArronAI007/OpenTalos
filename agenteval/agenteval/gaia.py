"""Import the public text-only GAIA subset into the local benchmark store."""

from __future__ import annotations

import asyncio

import httpx

from .benchmarks import BenchmarkCatalog
from .domain import EvalTask
from .http_retry import DEFAULT_PAGE_DELAY, get_json, hub_headers
from .policy import GAIA_LEVEL_TIMEOUTS, DEFAULT_TIMEOUT_SECONDS

_ROWS_URL = "https://datasets-server.huggingface.co/rows"
_DATASET = "sayan1101/gaia_filtered_text_only"
_PAGE_SIZE = 100
_PAGE_DELAY = DEFAULT_PAGE_DELAY


def _task_from_row(split: str, row: dict) -> EvalTask | None:
    question = str(row.get("Question") or "").strip()
    answer = str(row.get("Final answer") or "").strip()
    task_id = str(row.get("task_id") or "").strip()
    if not question or not answer or not task_id:
        return None
    level = str(row.get("Level") or "")
    return EvalTask.model_validate(
        {
            "schema_version": 1,
            "id": f"gaia-{split}-{task_id}",
            "name": f"GAIA {split} · Level {level} · {task_id[:8]}",
            "description": f"GAIA 2023 {split} text-only task",
            "turns": [{"content": question}],
            "timeout_seconds": GAIA_LEVEL_TIMEOUTS.get(
                level.strip(), DEFAULT_TIMEOUT_SECONDS
            ),
            "expected_reply": {
                "contains": [answer],
                "not_contains": [],
                "case_sensitive": True,
            },
            "expected_tools": {
                "required_tools": [],
                "forbidden_tools": [],
                "max_calls": None,
                "max_failures": None,
            },
            "workspace": {},
            "final_state": {},
            "metadata": {
                "source": "hf:gaia-text-only",
                "benchmark_id": "gaia",
                "split": split,
                "level": level,
                "task_id": task_id,
                "answer_policy": "verify-with-tools"
                if level.strip() == "1"
                else "answer-directly",
            },
        }
    )


async def import_gaia_text_tasks(
    catalog: BenchmarkCatalog,
    *,
    split: str = "all",
) -> dict[str, int]:
    splits = ["validation", "test"] if split == "all" else [split]
    tasks: list[EvalTask] = []
    counts: dict[str, int] = {}
    async with httpx.AsyncClient(timeout=60) as client:
        for current in splits:
            offset = 0
            total = None
            imported = 0
            while total is None or offset < total:
                payload = await get_json(
                    client,
                    _ROWS_URL,
                    params={
                        "dataset": _DATASET,
                        "config": "default",
                        "split": current,
                        "offset": offset,
                        "length": _PAGE_SIZE,
                    },
                    headers=hub_headers(),
                )
                if total is None:
                    total = int(payload.get("num_rows_total") or 0)
                rows = payload.get("rows") or []
                if not rows:
                    break
                for item in rows:
                    task = _task_from_row(current, item.get("row") or {})
                    if task is not None:
                        tasks.append(task)
                        imported += 1
                offset += len(rows)
                if _PAGE_DELAY > 0 and (total is None or offset < total):
                    await asyncio.sleep(_PAGE_DELAY)
            counts[current] = imported
    if not tasks:
        raise ValueError("GAIA text-only import returned no tasks")
    catalog.install_tasks("gaia", tasks)
    return counts
