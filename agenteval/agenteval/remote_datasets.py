"""Import benchmark datasets from mainstream hubs (Hugging Face / ModelScope).

The built-in suites ship their own row parsers. This module covers arbitrary
public datasets: it downloads the tabular rows from Hugging Face (Hub parquet
CDN first, rows API fallback) or ModelScope (dataset repo tree + raw files),
auto-detects the question/answer/choices fields and turns each row into an
LLM ``EvalTask`` with the matching deterministic grader.
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any, Literal

import httpx

from .benchmarks import STANDARD_BENCHMARKS, BenchmarkCatalog, BenchmarkSpec
from .datasets import (
    _HUB_PARQUET_URL,
    _llm_task,
    _numeric_answer_literal,
    _parquet_rows,
    _rows_for_split,
    _slug,
)
from .domain import EvalTask
from .http_retry import get_bytes, get_json, hub_headers

RemoteSource = Literal["huggingface", "modelscope"]

_DATA_SUFFIXES = (".parquet", ".jsonl", ".json", ".csv")
_PREFERRED_SPLITS = ("test", "validation", "dev", "eval", "train")
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

_QUESTION_FIELDS = ("question", "problem", "prompt", "instruction", "input", "query", "text", "content")
_ANSWER_FIELDS = (
    "answer",
    "final_answer",
    "ground_truth",
    "target",
    "label",
    "solution",
    "output",
    "response",
    "reference",
    "reference_answer",
)
_CHOICE_FIELDS = ("choices", "options", "candidates")

_MODELSCOPE_TREE_URL = "https://modelscope.cn/api/v1/datasets/{dataset}/repo/tree"
_MODELSCOPE_FILE_URL = "https://modelscope.cn/api/v1/datasets/{dataset}/repo"
_HF_TREE_URL = "https://huggingface.co/api/datasets/{dataset}/tree/main"


# ---------------------------------------------------------------------------
# File / row parsing
# ---------------------------------------------------------------------------


def _parse_file_rows(name: str, payload: bytes) -> list[dict[str, Any]]:
    lower = name.lower()
    if lower.endswith(".parquet"):
        return _parquet_rows(payload)
    text = payload.decode("utf-8-sig", errors="replace")
    if lower.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(text))
        return [dict(row) for row in reader if row]
    if lower.endswith(".jsonl"):
        rows: list[dict[str, Any]] = []
        for line in text.split("\n"):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                rows.append(value)
        return rows
    try:
        parsed = json.loads(text)
    except ValueError:
        return _parse_file_rows(name + ".jsonl", payload)
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        for key in ("rows", "data", "examples", "instances"):
            value = parsed.get(key)
            if isinstance(value, list):
                return [
                    item.get("row", item) if isinstance(item, dict) else item
                    for item in value
                    if isinstance(item, dict)
                ]
        return [parsed]
    return []


# ---------------------------------------------------------------------------
# Hugging Face
# ---------------------------------------------------------------------------


async def _fetch_huggingface_rows(
    client: httpx.AsyncClient,
    dataset: str,
    *,
    config: str | None = None,
    split: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    headers = hub_headers()
    listing: Any = None
    listing_error: Exception | None = None
    try:
        listing = await get_json(
            client,
            _HUB_PARQUET_URL.format(dataset=dataset),
            headers=headers,
        )
    except Exception as error:  # noqa: BLE001 - fall back to other endpoints
        listing_error = error
        text = str(error)
        if "401" in text or "403" in text:
            raise ValueError(
                f"HuggingFace 数据集 {dataset} 需要登录/授权：请设置 HF_TOKEN 环境变量"
                "（gated 数据集需先在网页上接受协议）"
            ) from error
    if isinstance(listing, dict) and listing:
        available_configs = list(listing)
        preferred_config = next(
            (name for name in ("default", "main") if name in listing),
            sorted(available_configs)[0],
        )
        resolved_config = config if config in listing else preferred_config
        splits = listing.get(resolved_config)
        if isinstance(splits, dict) and splits:
            resolved_split = (
                split
                if split in splits
                else next((s for s in _PREFERRED_SPLITS if s in splits), sorted(splits)[0])
            )
            rows: list[dict[str, Any]] = []
            for url in splits[resolved_split]:
                payload = await get_bytes(client, str(url), headers=headers)
                rows.extend(_parquet_rows(payload))
            return rows, {
                "platform": "huggingface",
                "dataset": dataset,
                "config": resolved_config,
                "split": resolved_split,
            }
    # Fallback 1: datasets-server rows API (config/split must be known).
    resolved_config = config or "default"
    resolved_split = split or "test"
    rows_error: Exception | None = None
    try:
        rows = await _rows_for_split(
            client, dataset, resolved_split, config=resolved_config
        )
        return rows, {
            "platform": "huggingface",
            "dataset": dataset,
            "config": resolved_config,
            "split": resolved_split,
        }
    except Exception as error:  # noqa: BLE001 - fall back to the file tree
        rows_error = error
    # Fallback 2: raw data files from the Hub tree.
    try:
        tree = await get_json(
            client,
            _HF_TREE_URL.format(dataset=dataset),
            headers=headers,
        )
    except Exception as error:  # noqa: BLE001
        raise ValueError(
            f"无法读取 HuggingFace 数据集 {dataset}：{listing_error or rows_error or error}"
        ) from error
    files = [
        str(item.get("path"))
        for item in tree
        if isinstance(item, dict)
        and str(item.get("path") or "").lower().endswith(_DATA_SUFFIXES)
    ]
    if split:
        preferred = [f for f in files if split in f]
        files = preferred or files
    if not files:
        raise ValueError(
            f"HuggingFace 数据集 {dataset} 没有可读取的 parquet/jsonl/json/csv 数据文件"
        )
    # Prefer parquet, then jsonl/json/csv.
    for suffix in (".parquet", ".jsonl", ".json", ".csv"):
        matched = [f for f in files if f.lower().endswith(suffix)]
        if matched:
            files = sorted(matched)
            break
    rows = []
    for path in files[:50]:
        payload = await get_bytes(
            client,
            f"https://huggingface.co/datasets/{dataset}/resolve/main/{path}",
            headers=headers,
        )
        rows.extend(_parse_file_rows(path, payload))
    return rows, {
        "platform": "huggingface",
        "dataset": dataset,
        "config": config,
        "split": split or "all",
        "files": files[:5],
    }


# ---------------------------------------------------------------------------
# ModelScope
# ---------------------------------------------------------------------------


async def _modelscope_files(
    client: httpx.AsyncClient, dataset: str, root: str = ""
) -> list[str]:
    files: list[str] = []
    page = 1
    while True:
        payload = await get_json(
            client,
            _MODELSCOPE_TREE_URL.format(dataset=dataset),
            params={
                "Revision": "master",
                "Root": root,
                "PageSize": 100,
                "PageNumber": page,
            },
        )
        data = payload.get("Data") if isinstance(payload, dict) else None
        entries = data.get("Files") if isinstance(data, dict) else None
        if not isinstance(entries, list) or not entries:
            break
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            path = str(entry.get("Path") or "")
            if entry.get("Type") == "tree":
                files.extend(await _modelscope_files(client, dataset, path))
            elif path:
                files.append(path)
        if len(entries) < 100:
            break
        page += 1
    return files


async def _fetch_modelscope_rows(
    client: httpx.AsyncClient,
    dataset: str,
    *,
    config: str | None = None,
    split: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    all_files = await _modelscope_files(client, dataset)
    files = [f for f in all_files if f.lower().endswith(_DATA_SUFFIXES)]
    if not files:
        raise ValueError(
            f"ModelScope 数据集 {dataset} 中没有 parquet/jsonl/json/csv 数据文件"
        )
    # ModelScope mirrors keep the HF layout: <config>/<split>-*.parquet (e.g.
    # openai/gsm8k has main/ and socratic/; only one config must be imported).
    top_dirs = sorted({f.split("/", 1)[0] for f in files if "/" in f})
    resolved_config = config
    if resolved_config is None and top_dirs:
        resolved_config = next(
            (name for name in ("default", "main") if name in top_dirs),
            top_dirs[0],
        )
    candidates = files
    if resolved_config:
        filtered = [
            f
            for f in candidates
            if f.split("/", 1)[0] == resolved_config
            or (len(top_dirs) == 0 and resolved_config in f)
        ]
        candidates = filtered or candidates
    if split:
        filtered = [f for f in candidates if split in f]
        candidates = filtered or candidates
    for suffix in (".parquet", ".jsonl", ".json", ".csv"):
        matched = [f for f in candidates if f.lower().endswith(suffix)]
        if matched:
            candidates = sorted(matched)
            break
    rows: list[dict[str, Any]] = []
    used = candidates[:50]
    for path in used:
        payload = await get_bytes(
            client,
            _MODELSCOPE_FILE_URL.format(dataset=dataset),
            params={"Revision": "master", "FilePath": path},
        )
        rows.extend(_parse_file_rows(path, payload))
    resolved_split = split or next(
        (
            s
            for s in _PREFERRED_SPLITS
            if any(s in f.lower() for f in used)
        ),
        "all",
    )
    return rows, {
        "platform": "modelscope",
        "dataset": dataset,
        "config": resolved_config,
        "split": resolved_split,
        "files": used[:5],
    }


async def fetch_remote_rows(
    source: str,
    dataset: str,
    *,
    config: str | None = None,
    split: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Download the tabular rows of one public dataset from HF or ModelScope."""
    dataset = dataset.strip().strip("/")
    if not dataset:
        raise ValueError("dataset 不能为空")
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
        if source == "huggingface":
            return await _fetch_huggingface_rows(
                client, dataset, config=config, split=split
            )
        if source == "modelscope":
            return await _fetch_modelscope_rows(
                client, dataset, config=config, split=split
            )
    raise ValueError("source 必须是 huggingface 或 modelscope")


# ---------------------------------------------------------------------------
# Generic row builder
# ---------------------------------------------------------------------------


def _pick_field(
    row: dict[str, Any], override: str | None, candidates: tuple[str, ...]
) -> str | None:
    lowered = {str(key).lower(): key for key in row}
    if override:
        if override in row:
            return override
        if override.lower() in lowered:
            return lowered[override.lower()]
        return None
    for name in candidates:
        if name in row:
            return name
        if name in lowered:
            return lowered[name]
    return None


def _looks_like_math(answer: str) -> bool:
    return bool(re.search(r"[\\^_]", answer)) or "{" in answer


def build_generic_llm_tasks(
    rows: list[dict[str, Any]],
    *,
    benchmark_id: str,
    benchmark_name: str,
    question_field: str | None = None,
    answer_field: str | None = None,
    choices_field: str | None = None,
    limit: int | None = None,
    source: str = "remote",
) -> list[EvalTask]:
    if not rows or not isinstance(rows[0], dict):
        raise ValueError("远程数据集没有任何数据行")
    first = rows[0]
    qkey = _pick_field(first, question_field, _QUESTION_FIELDS)
    akey = _pick_field(first, answer_field, _ANSWER_FIELDS)
    ckey = _pick_field(first, choices_field, _CHOICE_FIELDS)
    if qkey is None or akey is None:
        keys = ", ".join(sorted(str(key) for key in first.keys()))
        raise ValueError(
            f"无法识别题目/答案字段（数据行字段：{keys}）；请指定 question_field 与 answer_field"
        )
    tasks: list[EvalTask] = []
    for index, row in enumerate(rows):
        if limit is not None and len(tasks) >= limit:
            break
        question = row.get(qkey)
        answer = row.get(akey)
        if question is None or answer is None or not str(question).strip():
            continue
        question_text = str(question).strip()
        prompt = question_text
        expected: dict[str, Any] | None = None
        raw_choices = row.get(ckey) if ckey else None
        choices = (
            [str(item) for item in raw_choices]
            if isinstance(raw_choices, (list, tuple))
            else None
        )
        if choices and 2 <= len(choices) <= len(_LETTERS):
            answer_index: int | None = None
            if isinstance(answer, bool):
                answer_index = None
            elif isinstance(answer, int) and 0 <= answer < len(choices):
                answer_index = answer
            elif isinstance(answer, float) and answer == int(answer) and 0 <= int(answer) < len(choices):
                answer_index = int(answer)
            elif isinstance(answer, str):
                raw = answer.strip()
                letters = _LETTERS[: len(choices)]
                if len(raw) == 1 and raw.upper() in letters:
                    answer_index = letters.index(raw.upper())
                elif raw.isdigit() and int(raw) < len(choices):
                    answer_index = int(raw)
                else:
                    lowered_choices = [item.strip().casefold() for item in choices]
                    if raw.casefold() in lowered_choices:
                        answer_index = lowered_choices.index(raw.casefold())
            if answer_index is not None:
                letters = _LETTERS[: len(choices)]
                options = "\n".join(
                    f"{letters[pos]}. {choice}" for pos, choice in enumerate(choices)
                )
                prompt = (
                    f"{question_text}\n\n{options}\n\n"
                    f"请只回答正确选项的字母（{'/'.join(letters)}），不要解释。"
                )
                expected = {
                    "mode": "choice",
                    "answer": letters[answer_index],
                    "choices": choices,
                }
        if expected is None:
            answer_text = str(answer).strip()
            # GSM8K-style answers carry the rationale plus "#### <final>";
            # grade the final answer, not the whole derivation.
            if "####" in answer_text:
                final = answer_text.rsplit("####", 1)[-1].strip()
                if final:
                    answer_text = final
            numeric = _numeric_answer_literal(answer_text)
            if numeric is not None:
                expected = {"mode": "numeric", "answer": numeric, "tolerance": 1e-4}
            elif _looks_like_math(answer_text):
                expected = {"mode": "math", "answer": answer_text}
            else:
                expected = {"mode": "exact", "answer": answer_text}
        tasks.append(
            _llm_task(
                benchmark_id=benchmark_id,
                source=source,
                split="imported",
                slug=f"{index}",
                name=f"{benchmark_name} · #{index}",
                prompt=prompt,
                answer=expected,
                extra={"remote_row": index},
            )
        )
    if not tasks:
        raise ValueError("远程数据集没有解析出任何有效行（请检查字段映射）")
    return tasks


async def import_remote_benchmark(
    catalog: BenchmarkCatalog,
    *,
    source: str,
    dataset: str,
    name: str | None = None,
    benchmark_id: str | None = None,
    config: str | None = None,
    split: str | None = None,
    question_field: str | None = None,
    answer_field: str | None = None,
    choices_field: str | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """Download one public dataset and register it as a custom LLM benchmark."""
    rows, resolved = await fetch_remote_rows(
        source, dataset, config=config, split=split
    )
    resolved_id = (benchmark_id or "").strip()
    if not resolved_id:
        suffix = resolved.get("split") or "all"
        resolved_id = _slug(f"{dataset}-{suffix}")[:96]
    resolved_id = _slug(resolved_id)
    if any(item.id == resolved_id for item in STANDARD_BENCHMARKS):
        raise ValueError(
            f"{resolved_id} 是内置评估集 ID；请换一个 benchmark_id 或名称"
        )
    benchmark_name = (name or "").strip() or f"{dataset} ({resolved.get('split') or 'all'})"
    source_url = (
        f"https://huggingface.co/datasets/{dataset}"
        if source == "huggingface"
        else f"https://modelscope.cn/datasets/{dataset}"
    )
    tasks = build_generic_llm_tasks(
        rows,
        benchmark_id=resolved_id,
        benchmark_name=benchmark_name,
        question_field=question_field,
        answer_field=answer_field,
        choices_field=choices_field,
        limit=limit,
        source=f"{source}:{dataset}",
    )
    spec = BenchmarkSpec(
        id=resolved_id,
        name=benchmark_name,
        category="general",
        description=f"从 {source} 导入：{dataset}（自动字段映射与判分）",
        source_url=source_url,
        official_variants=[str(resolved.get("split") or "all")],
        environment="单轮纯文本 API 调用，无工具、无工作区。",
        scoring="准确率（自动映射：选择题 / 数值 / 数学等价 / 精确匹配）",
        install_hint=f"由远程导入创建：{source}:{dataset}",
        metric="Acc",
        target_kinds=["llm"],
    )
    catalog.register_custom(spec)
    count = catalog.install_tasks(resolved_id, tasks)
    return {
        "benchmark_id": resolved_id,
        "name": benchmark_name,
        "task_count": count,
        "source": source,
        "dataset": dataset,
        "resolved": resolved,
        "source_url": source_url,
    }


__all__ = [
    "build_generic_llm_tasks",
    "fetch_remote_rows",
    "import_remote_benchmark",
]
