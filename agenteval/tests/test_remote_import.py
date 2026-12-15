from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from agenteval.benchmarks import BenchmarkCatalog
from agenteval.grading import grade_answer
from agenteval.remote_datasets import (
    _fetch_huggingface_rows,
    _fetch_modelscope_rows,
    build_generic_llm_tasks,
)
from agenteval.service import EvaluationService, ServiceSettings, create_app
from agenteval.service_store import EvalServiceStore


ROWS = [
    {"question": "Which is prime?", "options": ["4", "5", "6"], "answer": 1},
    {"question": "2 + 2 = ?", "answer": 4},
    {"question": "Capital of France?", "answer": "Paris"},
    {"question": "Simplify x.", "answer": "x^2+1"},
]


def _parquet_bytes(rows: list[dict[str, Any]]) -> bytes:
    pyarrow = pytest.importorskip("pyarrow")
    import pyarrow.parquet as parquet

    table = pyarrow.Table.from_pylist(rows)
    buffer = io.BytesIO()
    parquet.write_table(table, buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Generic row builder
# ---------------------------------------------------------------------------


def test_generic_builder_detects_choice_numeric_exact_and_math() -> None:
    tasks = build_generic_llm_tasks(
        ROWS, benchmark_id="remote-demo", benchmark_name="Remote Demo"
    )
    assert [task.expected_answer.mode for task in tasks] == [
        "choice",
        "numeric",
        "exact",
        "math",
    ]
    assert tasks[0].expected_answer.answer == "B"
    assert "B. 5" in tasks[0].turns[0].content
    assert grade_answer(tasks[0], "The answer is B.") is True
    assert grade_answer(tasks[1], "#### 4") is True
    # Exact grading extracts the final answer from prose...
    assert grade_answer(tasks[2], "The answer is Paris.") is True
    assert grade_answer(tasks[3], r"\boxed{x^2+1}") is True


def test_exact_grader_does_not_match_inside_words() -> None:
    tasks = build_generic_llm_tasks(
        [{"question": "yes or no?", "answer": "no"}],
        benchmark_id="remote-demo",
        benchmark_name="Remote Demo",
    )
    assert grade_answer(tasks[0], "I know the answer.") is False
    assert grade_answer(tasks[0], "no") is True


def test_generic_builder_supports_field_overrides_and_reports_keys() -> None:
    rows = [{"q": "1 + 1?", "a": "2"}, {"q": "2 + 2?", "a": "4"}]
    with pytest.raises(ValueError, match="a, q"):
        build_generic_llm_tasks(rows, benchmark_id="x", benchmark_name="X")
    tasks = build_generic_llm_tasks(
        rows,
        benchmark_id="x",
        benchmark_name="X",
        question_field="q",
        answer_field="a",
        limit=1,
    )
    assert len(tasks) == 1
    assert tasks[0].expected_answer.answer == "2"


def test_generic_builder_choice_by_text_and_letter() -> None:
    rows = [
        {"question": "Q1", "choices": ["red", "blue"], "answer": "blue"},
        {"question": "Q2", "choices": ["red", "blue"], "answer": "b"},
    ]
    tasks = build_generic_llm_tasks(rows, benchmark_id="x", benchmark_name="X")
    assert [task.expected_answer.answer for task in tasks] == ["B", "B"]


# ---------------------------------------------------------------------------
# Remote fetchers (HuggingFace + ModelScope) with mocked HTTP helpers
# ---------------------------------------------------------------------------


async def test_huggingface_parquet_listing_returns_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listing: dict[str, Any] = {
        "default": {
            "validation": ["https://parquet/validation-0"],
            "test": ["https://parquet/test-0"],
        }
    }

    async def fake_get_json(_client, url, **_kwargs):
        assert url.endswith("/org/dataset/parquet")
        return listing

    async def fake_get_bytes(_client, url, **_kwargs):
        assert url.endswith("test-0")
        return _parquet_bytes(ROWS[:2])

    monkeypatch.setattr("agenteval.remote_datasets.get_json", fake_get_json)
    monkeypatch.setattr("agenteval.remote_datasets.get_bytes", fake_get_bytes)
    async with httpx.AsyncClient() as client:
        rows, resolved = await _fetch_huggingface_rows(client, "org/dataset")

    # No split requested: "test" wins over "validation".
    assert resolved == {
        "platform": "huggingface",
        "dataset": "org/dataset",
        "config": "default",
        "split": "test",
    }
    assert [row["question"] for row in rows] == [row["question"] for row in ROWS[:2]]
    assert rows[1]["answer"] == 4


async def test_modelscope_tree_downloads_matching_parquet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages: dict[str, dict[str, Any]] = {
        "": {
            "Data": {
                "Files": [
                    {"Type": "tree", "Path": "main"},
                    {"Type": "blob", "Path": "README.md"},
                ]
            }
        },
        "main": {
            "Data": {
                "Files": [
                    {"Type": "blob", "Path": "main/train-00000-of-00001.parquet"},
                    {"Type": "blob", "Path": "main/test-00000-of-00001.parquet"},
                ]
            }
        },
    }

    async def fake_get_json(_client, url, *, params=None, **_kwargs):
        assert "/AI-ModelScope/gsm8k/repo/tree" in url
        return pages[(params or {}).get("Root", "")]

    async def fake_get_bytes(_client, url, *, params=None, **_kwargs):
        assert "/AI-ModelScope/gsm8k/repo" in url
        assert (params or {}).get("FilePath") == "main/test-00000-of-00001.parquet"
        return _parquet_bytes(ROWS[:2])

    monkeypatch.setattr("agenteval.remote_datasets.get_json", fake_get_json)
    monkeypatch.setattr("agenteval.remote_datasets.get_bytes", fake_get_bytes)
    async with httpx.AsyncClient() as client:
        rows, resolved = await _fetch_modelscope_rows(
            client, "AI-ModelScope/gsm8k", split="test"
        )

    assert resolved["platform"] == "modelscope"
    assert resolved["files"] == ["main/test-00000-of-00001.parquet"]
    assert [row["question"] for row in rows] == [row["question"] for row in ROWS[:2]]


# ---------------------------------------------------------------------------
# Service endpoint creates a custom benchmark
# ---------------------------------------------------------------------------


def _service(tmp_path: Path) -> EvaluationService:
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    return EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
    )


async def test_import_remote_endpoint_registers_custom_benchmark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_fetch(source, dataset, *, config=None, split=None):
        return ROWS, {
            "platform": source,
            "dataset": dataset,
            "config": config,
            "split": "test",
        }

    monkeypatch.setattr("agenteval.remote_datasets.fetch_remote_rows", fake_fetch)
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        created = await http.post(
            "/benchmarks/import-remote",
            json={
                "source": "modelscope",
                "dataset": "AI-ModelScope/gsm8k",
                "name": "MS GSM8K",
                "benchmark_id": "ms-gsm8k",
            },
        )
        benchmarks = await http.get("/benchmarks")
        tasks = await http.get("/benchmarks/ms-gsm8k/tasks")
        builtin = await http.post(
            "/benchmarks/import-remote",
            json={
                "source": "huggingface",
                "dataset": "org/ds",
                "benchmark_id": "mmlu",
            },
        )

    assert created.status_code == 201, created.text
    payload = created.json()
    assert payload["benchmark_id"] == "ms-gsm8k"
    assert payload["task_count"] == 4
    assert payload["source_url"] == "https://modelscope.cn/datasets/AI-ModelScope/gsm8k"

    by_id = {item["id"]: item for item in benchmarks.json()["benchmarks"]}
    assert by_id["ms-gsm8k"]["installed"] is True
    assert by_id["ms-gsm8k"]["task_count"] == 4
    assert by_id["ms-gsm8k"]["target_kinds"] == ["llm"]
    assert by_id["ms-gsm8k"]["metric"] == "Acc"
    assert by_id["ms-gsm8k"]["name"] == "MS GSM8K"

    task_rows = tasks.json()["tasks"]
    assert len(task_rows) == 4
    assert task_rows[0]["expected_answer"]["mode"] == "choice"

    # Custom definitions persist next to the installed task set.
    catalog = BenchmarkCatalog(tmp_path / "data")
    assert [spec.id for spec in catalog.custom_specs()] == ["ms-gsm8k"]

    assert builtin.status_code == 422
    assert "内置评估集" in builtin.json()["detail"]

    await service.aclose()


async def test_import_remote_reports_bad_mapping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_fetch(_source, _dataset, *, config=None, split=None):
        return [{"foo": "bar"}], {"platform": "huggingface", "split": "test"}

    monkeypatch.setattr("agenteval.remote_datasets.fetch_remote_rows", fake_fetch)
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post(
            "/benchmarks/import-remote",
            json={"source": "huggingface", "dataset": "org/weird"},
        )

    assert response.status_code == 422
    assert "foo" in response.json()["detail"]
    await service.aclose()


async def test_modelscope_prefers_the_main_config_over_socratic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages: dict[str, dict[str, Any]] = {
        "": {
            "Data": {
                "Files": [
                    {"Type": "tree", "Path": "main"},
                    {"Type": "tree", "Path": "socratic"},
                ]
            }
        },
        "main": {
            "Data": {"Files": [{"Type": "blob", "Path": "main/test-0.parquet"}]}
        },
        "socratic": {
            "Data": {
                "Files": [{"Type": "blob", "Path": "socratic/test-0.parquet"}]
            }
        },
    }

    async def fake_get_json(_client, _url, *, params=None, **_kwargs):
        return pages[(params or {}).get("Root", "")]

    async def fake_get_bytes(_client, _url, *, params=None, **_kwargs):
        assert (params or {}).get("FilePath") == "main/test-0.parquet"
        return _parquet_bytes(ROWS[:2])

    monkeypatch.setattr("agenteval.remote_datasets.get_json", fake_get_json)
    monkeypatch.setattr("agenteval.remote_datasets.get_bytes", fake_get_bytes)
    async with httpx.AsyncClient() as client:
        rows, resolved = await _fetch_modelscope_rows(
            client, "AI-ModelScope/gsm8k", split="test"
        )

    assert resolved["config"] == "main"
    assert resolved["files"] == ["main/test-0.parquet"]
    assert len(rows) == 2


def test_generic_builder_extracts_gsm8k_final_answer() -> None:
    rows = [
        {
            "question": "Tom has 3 apples and buys 4 more.",
            "answer": "3 + 4 = 7\n#### 7",
        }
    ]
    tasks = build_generic_llm_tasks(rows, benchmark_id="x", benchmark_name="X")
    assert tasks[0].expected_answer.mode == "numeric"
    assert tasks[0].expected_answer.answer == "7"
