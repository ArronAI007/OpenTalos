from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from agenteval.benchmarks import BenchmarkCatalog
from agenteval.cli import main as cli_main
from agenteval.datasets import (
    _fetch_rows,
    _parquet_rows,
    _rows_for_split,
    import_benchmark_payload,
    parse_benchmark_payload,
)
from agenteval.http_retry import hub_headers
from agenteval.domain import EvalTask
from agenteval.service import EvaluationService, ServiceSettings, create_app
from agenteval.service_store import EvalServiceStore


MMLU_ROW = {
    "question": "2 + 2 = ?",
    "choices": ["3", "4", "5", "6"],
    "answer": 1,
    "subject": "math",
}
GSM8K_ROW = {"question": "2+2?", "answer": "#### 4"}


def test_parse_official_rows_as_json_array() -> None:
    tasks = parse_benchmark_payload("gsm8k", json.dumps([GSM8K_ROW]))
    assert [task.id for task in tasks] == ["gsm8k-manual-0"]
    assert tasks[0].expected_answer.mode == "numeric"
    assert tasks[0].expected_answer.answer == "4"


def test_parse_rows_from_datasets_server_wrapper() -> None:
    payload = {"rows": [{"row": MMLU_ROW}, {"row": MMLU_ROW}]}
    tasks = parse_benchmark_payload("mmlu", payload)
    assert len(tasks) == 2
    assert tasks[0].expected_answer.mode == "choice"
    assert tasks[0].expected_answer.answer == "B"


def test_parse_rows_from_jsonl_and_skip_unusable_rows() -> None:
    text = "\n".join(
        [
            json.dumps(MMLU_ROW),
            json.dumps({"question": "broken", "choices": ["only"], "answer": 5}),
        ]
    )
    tasks = parse_benchmark_payload("mmlu", text)
    assert len(tasks) == 1


def test_parse_normalized_eval_task_jsonl() -> None:
    task = {
        "schema_version": 1,
        "id": "custom-llm-1",
        "name": "custom",
        "turns": [{"content": "say hi"}],
        "expected_answer": {"mode": "exact", "answer": "hi"},
    }
    tasks = parse_benchmark_payload("mmlu", json.dumps(task))
    assert [item.id for item in tasks] == ["custom-llm-1"]
    assert tasks[0].expected_answer.mode == "exact"


def test_parse_rejects_garbage_and_unknown_row_layout() -> None:
    with pytest.raises(ValueError, match="为空"):
        parse_benchmark_payload("mmlu", "   ")
    with pytest.raises(ValueError, match="不是合法 JSON"):
        parse_benchmark_payload("mmlu", "not json at all")
    with pytest.raises(ValueError, match="没有内置的官方数据行解析器"):
        parse_benchmark_payload("terminal-bench", json.dumps([{"instruction": "x"}]))
    with pytest.raises(ValueError, match="没有从文件里解析出任何任务"):
        parse_benchmark_payload("gsm8k", json.dumps([{"question": "x", "answer": "no digits"}]))
    with pytest.raises(ValueError, match="第 1 条任务无效"):
        parse_benchmark_payload(
            "mmlu",
            json.dumps([{"id": "bad", "turns": [{"content": "x"}], "expected_answer": {"mode": "numeric", "answer": "abc"}}]),
        )


def test_import_payload_installs_into_the_catalog(tmp_path: Path) -> None:
    catalog = BenchmarkCatalog(tmp_path)
    count = import_benchmark_payload(catalog, "gsm8k", json.dumps([GSM8K_ROW]))
    assert count == 1
    listing = next(item for item in catalog.list() if item.id == "gsm8k")
    assert listing.installed is True
    assert listing.task_count == 1
    loaded = catalog.load_tasks("gsm8k")
    assert loaded[0].metadata["benchmark_id"] == "gsm8k"


def test_cli_import_file(tmp_path: Path) -> None:
    import io
    from contextlib import redirect_stdout

    source = tmp_path / "gsm8k.jsonl"
    source.write_text(json.dumps(GSM8K_ROW) + "\n", encoding="utf-8")
    data_dir = tmp_path / "data"
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        exit_code = cli_main(
            [
                "benchmarks",
                "import-file",
                "--benchmark",
                "gsm8k",
                "--file",
                str(source),
                "--data-dir",
                str(data_dir),
            ]
        )
    assert exit_code == 0
    printed = json.loads(buffer.getvalue())
    assert printed["benchmark"] == "gsm8k"
    assert printed["task_count"] == 1
    assert BenchmarkCatalog(data_dir).load_tasks("gsm8k")[0].expected_answer.answer == "4"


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


async def test_import_file_endpoint(tmp_path: Path) -> None:
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        imported = await client.post(
            "/benchmarks/gsm8k/import-file",
            content=json.dumps({"rows": [{"row": GSM8K_ROW}]}).encode("utf-8"),
        )
        benchmarks = await client.get("/benchmarks")
        tasks = await client.get("/benchmarks/gsm8k/tasks")
        empty = await client.post("/benchmarks/gsm8k/import-file", content=b"  ")
        garbage = await client.post("/benchmarks/gsm8k/import-file", content=b"nope")
        unknown = await client.post("/benchmarks/nope/import-file", content=b"{}")

    assert imported.status_code == 200, imported.text
    payload = imported.json()
    assert payload["benchmark_id"] == "gsm8k"
    assert payload["task_count"] == 1
    assert payload["mode"] == "file"
    listing = {item["id"]: item for item in benchmarks.json()["benchmarks"]}["gsm8k"]
    assert listing["installed"] is True
    assert listing["task_count"] == 1
    assert tasks.json()["tasks"][0]["expected_answer"]["answer"] == "4"
    assert empty.status_code == 422
    assert "导入失败" in garbage.json()["detail"]
    assert unknown.status_code == 404

    await service.aclose()


async def test_fetch_rows_pages_concurrently_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    total = 250
    pages: dict[int, list[dict[str, Any]]] = {}
    requests: list[int] = []

    for start in range(0, total, 100):
        pages[start] = [
            {"row": {"index": index}}
            for index in range(start, min(start + 100, total))
        ]

    def handler(request: httpx.Request) -> httpx.Response:
        offset = int(dict(request.url.params)["offset"])
        requests.append(offset)
        return httpx.Response(
            200,
            json={
                "num_rows_total": total,
                "rows": [{"row": item["row"]} for item in pages[offset]],
            },
        )

    async def fake_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("agenteval.datasets._PAGE_DELAY", 0.0)
    monkeypatch.setattr("agenteval.datasets._PAGE_CONCURRENCY", 4)
    monkeypatch.setattr("agenteval.http_retry._default_sleep", fake_sleep)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rows = await _fetch_rows(client, "owner/dataset", "test", config="all")

    assert sorted(requests) == [0, 100, 200]
    assert [row["index"] for row in rows] == list(range(total))


def test_parquet_rows_roundtrip() -> None:
    pyarrow = pytest.importorskip("pyarrow")
    import pyarrow.parquet as parquet

    table = pyarrow.table(
        {
            "question": ["2 + 2 = ?", "3 + 3 = ?"],
            "choices": [["3", "4", "5", "6"], ["5", "6", "7", "8"]],
            "answer": [1, 1],
        }
    )
    buffer = io.BytesIO()
    parquet.write_table(table, buffer)
    rows = _parquet_rows(buffer.getvalue())
    assert rows == [
        {"question": "2 + 2 = ?", "choices": ["3", "4", "5", "6"], "answer": 1},
        {"question": "3 + 3 = ?", "choices": ["5", "6", "7", "8"], "answer": 1},
    ]


async def test_rows_for_split_prefers_parquet_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def parquet_ok(_client, dataset, split, *, config="default"):
        calls.append(f"parquet:{dataset}:{split}:{config}")
        return [MMLU_ROW]

    async def parquet_down(_client, dataset, split, *, config="default"):
        calls.append("parquet-fail")
        raise ImportError("pyarrow missing")

    async def rows_ok(_client, dataset, split, *, config="default"):
        calls.append(f"rows:{dataset}:{split}:{config}")
        return [MMLU_ROW]

    async def rows_down(_client, dataset, split, *, config="default"):
        calls.append("rows-fail")
        raise RuntimeError("429")

    monkeypatch.setattr("agenteval.datasets._fetch_rows_parquet", parquet_ok)
    monkeypatch.setattr("agenteval.datasets._fetch_rows", rows_ok)
    async with httpx.AsyncClient() as client:
        rows = await _rows_for_split(client, "cais/mmlu", "test", config="all")
    assert rows == [MMLU_ROW]
    assert calls == ["parquet:cais/mmlu:test:all"]

    calls.clear()
    monkeypatch.setattr("agenteval.datasets._fetch_rows_parquet", parquet_down)
    async with httpx.AsyncClient() as client:
        rows = await _rows_for_split(client, "cais/mmlu", "test", config="all")
    assert rows == [MMLU_ROW]
    assert calls == ["parquet-fail", "rows:cais/mmlu:test:all"]

    calls.clear()
    monkeypatch.setattr("agenteval.datasets._fetch_rows", rows_down)
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError, match="parquet 路径错误"):
            await _rows_for_split(client, "cais/mmlu", "test", config="all")


def test_hub_headers_reads_the_hf_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGING_FACE_HUB_TOKEN", raising=False)
    assert hub_headers() == {}
    monkeypatch.setenv("HF_TOKEN", " hf_test ")
    assert hub_headers() == {"Authorization": "Bearer hf_test"}
