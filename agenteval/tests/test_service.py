from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from agenteval.domain import (
    AgentTurnResult,
    EvalRun,
    EvalRunManifest,
    EvalTask,
    EvaluationTarget,
    ReplyScore,
    ToolScore,
    TurnResult,
)
from agenteval.datasets import DatasetImport
from agenteval.service import EvaluationService, ServiceSettings, create_app
from agenteval.service_store import EvalServiceStore


class FakeRunner:
    async def run(self, task: EvalTask) -> EvalRun:
        return _completed_run(task)


class FailingRunner:
    async def run(self, task: EvalTask) -> EvalRun:
        raise RuntimeError(f"runner exploded: {task.id}")


def _task() -> dict[str, Any]:
    return {
        "id": "service-smoke",
        "name": "service smoke",
        "turns": [{"content": "first"}, {"content": "second"}],
    }


def _completed_run(task: EvalTask) -> EvalRun:
    return EvalRun(
        manifest=EvalRunManifest(
            task_id=task.id,
            task_name=task.name,
            task_schema_version=task.schema_version,
            base_url="http://opentalos.test",
            model_name="mock-model",
            turn_count=len(task.turns),
        ),
        result=AgentTurnResult(
            task_id="task-1",
            session_id="session-1",
            reply="done",
            status="completed",
            turns=[
                TurnResult(
                    index=index,
                    instruction=turn.content,
                    reply="done",
                    status="completed",
                )
                for index, turn in enumerate(task.turns)
            ],
        ),
        score=ReplyScore(passed=True),
        tool_score=ToolScore(passed=True),
    )


def _service(tmp_path: Path, runner=FakeRunner) -> EvaluationService:
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    return EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
        runner_factory=lambda _client: runner(),
    )


async def test_service_persists_completed_run_and_report(tmp_path: Path) -> None:
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        created = await client.post("/evaluation-runs", json={"task": _task()})
        assert created.status_code == 202
        run_id = created.json()["id"]
        assert created.json()["status"] == "queued"

        completed = await service.wait(run_id)
        assert completed["status"] == "completed"
        assert completed["result"]["manifest"]["run_id"] == run_id

        fetched = await client.get(f"/evaluation-runs/{run_id}")
        report = await client.get(f"/evaluation-runs/{run_id}/report")
        listed = await client.get("/evaluation-runs")

    assert fetched.status_code == 200
    assert fetched.json()["status"] == "completed"
    assert report.status_code == 200
    assert report.json()["result"]["session_id"] == "session-1"
    assert report.json()["manifest"]["turn_count"] == 2
    assert listed.json()["runs"][0]["id"] == run_id

    await service.aclose()


async def test_service_uses_inspect_ai_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str, Path, EvaluationTarget]] = []

    def fake_inspect_run(
        task: EvalTask,
        *,
        base_url: str,
        log_dir: Path,
        target: EvaluationTarget,
    ) -> EvalRun:
        calls.append((task.id, base_url, log_dir, target))
        return _completed_run(task)

    monkeypatch.setitem(
        sys.modules,
        "agenteval.inspect_adapter",
        SimpleNamespace(run_inspect_eval_record=fake_inspect_run),
    )
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    service = EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
    )
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        created = await client.post("/evaluation-runs", json={"task": _task()})
        run_id = created.json()["id"]
        completed = await service.wait(run_id)

    assert created.status_code == 202
    assert completed["status"] == "completed"
    assert calls == [
        (
            "service-smoke",
            "http://opentalos.test",
            settings.data_dir / "inspect-logs",
            EvaluationTarget(
                kind="opentalos",
                target_id="opentalos",
                agent_id=None,
            ),
        )
    ]
    assert (settings.data_dir / "reports" / f"run-{run_id}.json").is_file()

    await service.aclose()


async def test_service_passes_external_target_to_inspect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[EvaluationTarget] = []

    def fake_inspect_run(
        task: EvalTask,
        *,
        base_url: str,
        log_dir: Path,
        target: EvaluationTarget,
    ) -> EvalRun:
        seen.append(target)
        return _completed_run(task)

    monkeypatch.setitem(
        sys.modules,
        "agenteval.inspect_adapter",
        SimpleNamespace(run_inspect_eval_record=fake_inspect_run),
    )
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    service = EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
    )
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)
    target = {
        "kind": "external",
        "target_id": "test-agent",
        "label": "Test Agent",
        "agent_id": "test-agent",
        "command": ["test-agent", "{prompt}"],
        "env": {"EVAL_TOKEN": "must-not-leak"},
    }

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        created = await client.post(
            "/evaluation-runs",
            json={"task": _task(), "target": target},
        )
        run_id = created.json()["id"]
        completed = await service.wait(run_id)

    assert created.status_code == 202
    assert completed["status"] == "completed"
    assert completed["target"]["kind"] == "external"
    assert completed["result"]["manifest"]["target_kind"] == "external"
    assert completed["result"]["manifest"]["target_id"] == "test-agent"
    assert "command" not in completed["target"]
    assert "env" not in completed["target"]
    assert seen == [EvaluationTarget.model_validate(target)]

    await service.aclose()


async def test_service_records_runner_failure_without_report(tmp_path: Path) -> None:
    service = _service(tmp_path, FailingRunner)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        created = await client.post("/evaluation-runs", json={"task": _task()})
        run_id = created.json()["id"]
        failed = await service.wait(run_id)
        report = await client.get(f"/evaluation-runs/{run_id}/report")
        missing = await client.get("/evaluation-runs/not-found")

    assert failed["status"] == "failed"
    assert failed["error"] == "runner exploded: service-smoke"
    assert report.status_code == 409
    assert missing.status_code == 404

    await service.aclose()


async def test_capabilities_are_scoped_to_configured_base_url(tmp_path: Path) -> None:
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    service = EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
    )
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        response = await client.get("/capabilities")

    assert response.status_code == 200
    assert response.json()["base_url"] == "http://opentalos.test"
    assert response.json()["adapter"] == "opentalos-http-v1"
    assert isinstance(response.json()["inspect_available"], bool)
    assert response.json()["benchmark_count"] == 25
    assert response.json()["llm_concurrency"] == 8
    assert response.json()["target_kinds"] == ["opentalos", "external", "llm"]

    await service.aclose()


async def test_service_lists_preloaded_benchmarks_and_targets(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        benchmarks = await client.get("/benchmarks")
        targets = await client.get("/targets")

    assert benchmarks.status_code == 200
    assert len(benchmarks.json()["benchmarks"]) == 25
    by_id = {item["id"]: item for item in benchmarks.json()["benchmarks"]}
    assert {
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
        "terminal-bench-science",
        "swe-sweep",
        "osworld-2.1",
        "mmlu",
        "mmlu-pro",
        "gsm8k",
        "hellaswag",
        "arc-challenge",
        "truthfulqa",
        "winogrande",
        "humaneval",
        "math-500",
        "thu-researchmath",
    } == set(by_id)
    assert all(
        by_id[item]["target_kinds"] == ["opentalos", "external"]
        for item in (
            "gaia",
            "swe-bench",
            "mle-bench",
        )
    )
    assert all(
        by_id[item]["target_kinds"] == ["llm"]
        for item in (
            "mmlu",
            "mmlu-pro",
            "gsm8k",
            "hellaswag",
            "arc-challenge",
            "truthfulqa",
            "winogrande",
            "humaneval",
                "math-500",
        )
    )
    assert all(
        by_id[item]["target_kinds"] == ["opentalos", "external"]
        for item in ("terminal-bench-science", "swe-sweep", "osworld-2.1")
    )
    assert by_id["swe-sweep"]["score_rule"] == "micro_average"
    assert targets.status_code == 200
    assert targets.json()["targets"][0]["kind"] == "opentalos"

    await service.aclose()


async def test_service_installs_benchmark_tasks(tmp_path: Path) -> None:
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)
    task = {**_task(), "id": "gaia-smoke", "name": "GAIA smoke"}

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        installed = await client.put(
            "/benchmarks/gaia/tasks",
            json={"tasks": [task]},
        )
        loaded = await client.get("/benchmarks/gaia/tasks")
        stored = await client.get("/evaluation-tasks/gaia-smoke")

    assert installed.status_code == 201
    assert installed.json()["task_count"] == 1
    assert loaded.status_code == 200
    assert loaded.json()["tasks"][0]["metadata"]["benchmark_id"] == "gaia"
    assert stored.status_code == 200

    await service.aclose()


async def test_service_runs_benchmark_for_multiple_agents(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_inspect_run(
        task: EvalTask,
        *,
        base_url: str,
        log_dir: Path,
        target: EvaluationTarget,
    ) -> EvalRun:
        run = _completed_run(task)
        run.manifest.target_kind = target.kind
        run.manifest.target_id = target.target_id
        run.manifest.target_label = target.label
        return run

    monkeypatch.setitem(
        sys.modules,
        "agenteval.inspect_adapter",
        SimpleNamespace(run_inspect_eval_record=fake_inspect_run),
    )
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    service = EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
    )
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)
    task = {**_task(), "id": "swe-smoke", "name": "SWE smoke"}
    targets = [
        {"kind": "opentalos", "target_id": "opentalos"},
        {
            "kind": "external",
            "target_id": "codex",
            "label": "Codex",
            "agent_id": "codex",
            "command": ["codex", "exec", "{prompt}"],
        },
    ]

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        await client.put("/benchmarks/swe-bench/tasks", json={"tasks": [task]})
        created = await client.post(
            "/benchmarks/swe-bench/runs",
            json={"targets": targets, "limit": 1},
        )
        run_ids = [run["id"] for run in created.json()["runs"]]
        for run_id in run_ids:
            await service.wait(run_id)
        leaderboard = await client.get("/benchmarks/swe-bench/leaderboard")

    assert created.status_code == 202
    assert created.json()["task_count"] == 1
    assert created.json()["target_count"] == 2
    assert leaderboard.status_code == 200
    assert len(leaderboard.json()["leaderboard"]) == 2
    assert leaderboard.json()["metric"] == "Pass rate"
    assert leaderboard.json()["metric_unit"] == "%"
    assert all(
        item["pass_rate"] == 1.0 and item["score"] == 100.0
        for item in leaderboard.json()["leaderboard"]
    )

    await service.aclose()


async def test_tasks_are_persisted_and_runs_can_reference_task_id(tmp_path: Path) -> None:
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        created = await client.post("/evaluation-tasks", json=_task())
        duplicate = await client.post("/evaluation-tasks", json=_task())
        listed = await client.get("/evaluation-tasks")
        run = await client.post(
            "/evaluation-runs",
            json={"task_id": "service-smoke"},
        )
        run_id = run.json()["id"]
        completed = await service.wait(run_id)
        deleted = await client.delete("/evaluation-tasks/service-smoke")
        missing = await client.get("/evaluation-tasks/service-smoke")

    assert created.status_code == 201
    assert created.json()["task"]["turns"][1]["content"] == "second"
    assert duplicate.status_code == 409
    assert listed.json()["tasks"][0]["id"] == "service-smoke"
    assert run.status_code == 202
    assert completed["status"] == "completed"
    assert deleted.status_code == 204
    assert missing.status_code == 404

    await service.aclose()


async def test_run_requires_exactly_one_task_source(tmp_path: Path) -> None:
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        empty = await client.post("/evaluation-runs", json={})
        both = await client.post(
            "/evaluation-runs",
            json={"task": _task(), "task_id": "service-smoke"},
        )

    assert empty.status_code == 422
    assert both.status_code == 422

    await service.aclose()


def test_store_marks_incomplete_runs_failed_after_restart(tmp_path: Path) -> None:
    path = tmp_path / "service.db"
    task = EvalTask.model_validate(_task())
    first = EvalServiceStore(path)
    run = first.create_run(task)
    first.start_run(run["id"])

    restarted = EvalServiceStore(path)
    recovered = restarted.get_run(run["id"])

    assert recovered is not None
    assert recovered["status"] == "failed"
    assert "service restarted" in recovered["error"]


class _MisbehavingRunner:
    """One wrong answer, two timeouts over the same GAIA task set."""

    def __init__(self, task: EvalTask) -> None:
        self.task = task

    async def run(self, task: EvalTask) -> EvalRun:
        if task.metadata.get("level") == "1":
            return EvalRun(
                manifest=EvalRunManifest(
                    task_id=task.id,
                    task_name=task.name,
                    task_schema_version=task.schema_version,
                    base_url="http://opentalos.test",
                    timeout_seconds=300,
                ),
                result=AgentTurnResult(
                    task_id="task-1",
                    reply="**100**",
                    status="completed",
                    latency_ms=41_000,
                ),
                score=ReplyScore(passed=False, missing=["3"]),
                tool_score=ToolScore(
                    passed=True,
                    verification_required=True,
                    verification_missing=True,
                ),
            )
        return EvalRun(
            manifest=EvalRunManifest(
                task_id=task.id,
                task_name=task.name,
                task_schema_version=task.schema_version,
                base_url="external://pi",
                target_kind="external",
                target_id="pi",
                timeout_seconds=600,
            ),
            result=AgentTurnResult(
                task_id="",
                status="failed",
                latency_ms=600_000,
                error="external Agent exceeded 600s",
                timed_out=True,
            ),
            score=ReplyScore(passed=False),
        )


async def test_failures_endpoint_labels_slow_runs_apart_from_wrong_ones(
    tmp_path: Path,
) -> None:
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    store = EvalServiceStore(settings.data_dir / "service.db")
    service = EvaluationService(
        settings,
        store=store,
        runner_factory=lambda _client: _MisbehavingRunner(EvalTask.model_validate(_task())),
    )
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)
    tasks = [
        {
            **_task(),
            "id": "gaia-level-1",
            "name": "GAIA validation · Level 1 · ec09fa32",
            "metadata": {"benchmark_id": "gaia", "level": "1"},
            "expected_reply": {"contains": ["3"], "case_sensitive": True},
        },
        {
            **_task(),
            "id": "gaia-level-2",
            "name": "GAIA validation · Level 2 · 04a04a9b",
            "metadata": {"benchmark_id": "gaia", "level": "2"},
        },
    ]
    # Injected runner factories only work with OpenTalos targets; the point of
    # this test is the failure labelling, not the transport.
    target = {"kind": "opentalos", "target_id": "opentalos"}

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        await client.put("/benchmarks/gaia/tasks", json={"tasks": tasks})
        created = await client.post(
            "/benchmarks/gaia/runs",
            json={"targets": [target], "limit": 2},
        )
        for run in created.json()["runs"]:
            await service.wait(run["id"])
        response = await client.get(
            "/benchmarks/gaia/failures",
            params={"target_kind": "opentalos", "target_id": "opentalos"},
        )

    payload = response.json()
    kinds = {failure["task_id"]: failure["kind"] for failure in payload["failures"]}
    assert kinds == {"gaia-level-1": "incorrect", "gaia-level-2": "timeout"}
    assert payload["summary"]["timeouts"] == 1
    assert payload["summary"]["incorrect"] == 1
    assert payload["summary"]["unverified"] == 1
    level_two = next(
        failure
        for failure in payload["failures"]
        if failure["task_id"] == "gaia-level-2"
    )
    assert level_two["timed_out"] is True
    assert level_two["kind_label"] == "超时"
    assert "超时" in level_two["reason"]
    assert "预算 600s" in level_two["reason"]
    assert level_two["prompt"] == "first\n\nsecond"
    level_one = next(
        failure
        for failure in payload["failures"]
        if failure["task_id"] == "gaia-level-1"
    )
    assert level_one["prompt"] == "first\n\nsecond"
    assert level_one["expected"] == "3"

    await service.aclose()


async def test_download_dataset_dispatches_to_the_selected_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_gaia(catalog, *, split: str = "all"):
        calls.append(f"hf:gaia:{split}")
        return {"validation": 2, "test": 3}

    def fake_repo(catalog, source, data_dir):
        calls.append(f"git:{source.benchmark_id}")
        catalog.install_tasks(
            source.benchmark_id,
            [
                EvalTask.model_validate(
                    {
                        "id": f"{source.benchmark_id}-1",
                        "name": f"{source.benchmark_id} 1",
                        "turns": [{"content": "run"}],
                        "metadata": {"scoring_mode": "record"},
                    }
                )
            ],
        )
        return DatasetImport(
            benchmark_id=source.benchmark_id,
            dataset="git:repo",
            mode=source.mode,
            task_count=1,
            splits={"all": 1},
            note=source.note,
        )

    monkeypatch.setattr("agenteval.datasets.import_gaia_text_tasks", fake_gaia)
    monkeypatch.setattr("agenteval.datasets._import_from_repo", fake_repo)
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        gaia = await client.post("/benchmarks/gaia/import-dataset")
        terminal = await client.post("/benchmarks/terminal-bench/import-dataset")

    assert gaia.status_code == 200
    assert gaia.json()["task_count"] == 5
    assert gaia.json()["mode"] == "scored"
    assert terminal.status_code == 200
    assert terminal.json()["mode"] == "record"
    # Each request only fetched the benchmark it was asked for.
    assert calls == ["hf:gaia:all", "git:terminal-bench"]

    await service.aclose()


async def test_benchmark_runs_accept_the_full_task_count_as_limit(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)
    tasks = [
        {**_task(), "id": f"limit-{index}", "name": f"limit {index}"}
        for index in range(3)
    ]

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        await client.put("/benchmarks/gaia/tasks", json={"tasks": tasks})
        created = await client.post(
            "/benchmarks/gaia/runs",
            json={"targets": [{"kind": "opentalos", "target_id": "opentalos"}], "limit": 3},
        )
        payload = created.json()
        for run in payload["runs"]:
            await service.wait(run["id"])

    assert payload["task_count"] == 3

    await service.aclose()


async def test_swe_bench_dataset_downloads_official_instances_as_record_tasks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        {
            "instance_id": "django__django-11099",
            "repo": "django/django",
            "base_commit": "abc123",
            "problem_statement": "Fix the thing.",
            "FAIL_TO_PASS": ["tests/test_x.py::test_y"],
        }
    ]

    async def fake_rows(_client, dataset: str, split: str, *, config: str = "default"):
        assert dataset == "SWE-bench/SWE-bench_Verified"
        assert split == "test"
        assert config == "default"
        return rows

    async def parquet_unavailable(_client, dataset, split, *, config="default"):
        raise ImportError("parquet disabled in this test")

    monkeypatch.setattr("agenteval.datasets._fetch_rows_parquet", parquet_unavailable)
    monkeypatch.setattr("agenteval.datasets._fetch_rows", fake_rows)
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/benchmarks/swe-bench/import-dataset")
        tasks = await client.get("/benchmarks/swe-bench/tasks")

    payload = response.json()
    assert response.status_code == 200
    assert payload["mode"] == "record"
    assert payload["task_count"] == 1

    task = tasks.json()["tasks"][0]
    assert task["id"] == "swe-bench-django__django-11099"
    assert task["metadata"]["scoring_mode"] == "record"
    assert task["metadata"]["base_commit"] == "abc123"
    assert task["expected_reply"]["contains"] == []
    assert "Fix the thing." in task["turns"][0]["content"]

    await service.aclose()


def test_catalog_reports_the_dataset_source_of_each_benchmark(tmp_path: Path) -> None:
    service = _service(tmp_path)
    app = create_app(service=service)

    import asyncio

    async def fetch() -> dict:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return (await client.get("/benchmarks")).json()

    payload = asyncio.run(fetch())
    by_id = {item["id"]: item for item in payload["benchmarks"]}
    assert by_id["gaia"]["dataset_mode"] == "scored"
    assert by_id["swe-bench"]["dataset_mode"] == "record"
    assert by_id["terminal-bench"]["dataset_mode"] == "record"
    assert by_id["terminal-bench"]["remote_dataset"].startswith("https://github.com/")
    assert by_id["swe-sweep"]["dataset_mode"] == "record"
    assert by_id["swe-sweep"]["remote_dataset"].endswith("swe-sweep.git")
    assert by_id["terminal-bench-science"]["remote_dataset"].endswith(
        "terminal-bench-science.git"
    )
    # Suite-wide invariant: every entry either has a download source or is
    # explicitly manual-only with an install hint.
    for item in payload["benchmarks"]:
        if item["remote_dataset"] is None:
            assert item["id"] in {"osworld-2.1", "thu-researchmath"}
            assert item["install_hint"]
        else:
            assert item["remote_dataset"]
    assert by_id["osworld"]["remote_dataset"].endswith("OSWorld.git")
    asyncio.run(service.aclose())


async def test_installed_benchmark_tasks_preload_in_bulk(tmp_path: Path) -> None:
    from agenteval.benchmarks import BenchmarkCatalog

    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    catalog = BenchmarkCatalog(settings.data_dir)
    tasks = [
        EvalTask.model_validate(
            {
                "id": f"mmlu-test-{index}",
                "name": f"MMLU · {index}",
                "turns": [{"content": f"question {index}"}],
            }
        )
        for index in range(3)
    ]
    catalog.install_tasks("mmlu", tasks)

    service = EvaluationService(settings, store=EvalServiceStore(settings.data_dir / "service.db"))
    create_app(service=service)
    stored = {item["id"] for item in service.store.list_tasks()}
    assert stored == {"mmlu-test-0", "mmlu-test-1", "mmlu-test-2"}

    # A second start reuses the stored rows instead of duplicating or failing.
    again = EvaluationService(settings, store=EvalServiceStore(settings.data_dir / "service.db"))
    create_app(service=again)
    assert len(again.store.list_tasks()) == 3
    await service.aclose()
    await again.aclose()


async def test_dataset_download_skips_existing_tasks_unless_forced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agenteval.benchmarks import BenchmarkCatalog
    from agenteval.datasets import DatasetImport

    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    catalog = BenchmarkCatalog(settings.data_dir)
    catalog.install_tasks(
        "gsm8k",
        [
            EvalTask.model_validate(
                {
                    "id": "gsm8k-1",
                    "name": "GSM8K 1",
                    "turns": [{"content": "2+2?"}],
                }
            )
        ],
    )
    calls: list[str] = []

    async def fake_import(_catalog, benchmark_id, *, data_dir=None):
        calls.append(benchmark_id)
        return DatasetImport(
            benchmark_id=benchmark_id,
            dataset="hf:openai/gsm8k",
            mode="scored",
            task_count=1,
            splits={"test": 1},
            note="note",
        )

    monkeypatch.setattr("agenteval.service.import_benchmark_dataset", fake_import)
    service = EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
    )
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        skipped = await http.post("/benchmarks/gsm8k/import-dataset")
        calls_after_skip = list(calls)
        # Uninstalled benchmark without a public source still explains itself.
        missing = await http.post("/benchmarks/osworld-2.1/import-dataset")
        forced = await http.post("/benchmarks/gsm8k/import-dataset?force=1")

    assert skipped.status_code == 200
    body = skipped.json()
    assert body["skipped"] is True
    assert body["task_count"] == 1
    assert "已存在" in body["message"]
    assert calls_after_skip == []  # short-circuited before any download

    assert missing.status_code == 422

    assert forced.status_code == 200
    assert forced.json()["skipped"] is False
    assert calls == ["gsm8k"]

    await service.aclose()


async def test_settings_endpoint_updates_concurrency_and_target_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=data_dir,
        max_concurrency=2,
        llm_concurrency=8,
    )
    service = EvaluationService(
        settings,
        store=EvalServiceStore(data_dir / "service.db"),
    )
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        updated = await http.put(
            "/settings",
            json={
                "agent_concurrency": 4,
                "llm_concurrency": 6,
                "target_timeouts": {"pi": 600},
            },
        )
        capabilities = await http.get("/capabilities")
        targets = await http.get("/targets")
        bad = await http.put("/settings", json={"target_timeouts": {"pi": 9999}})

    assert updated.status_code == 200
    assert updated.json()["agent_concurrency"] == 4
    assert updated.json()["llm_concurrency"] == 6
    assert updated.json()["target_timeouts"] == {"pi": 600.0}
    caps = capabilities.json()
    assert caps["max_concurrency"] == 4
    assert caps["llm_concurrency"] == 6
    assert caps["target_timeouts"] == {"pi": 600.0}
    pi_target = next(
        target for target in targets.json()["targets"] if target["target_id"] == "pi"
    )
    assert pi_target["timeout_seconds"] == 600.0
    assert bad.status_code == 422

    persist = data_dir / "settings.json"
    assert persist.is_file()

    monkeypatch.setenv("OPENTALOS_EVAL_DATA_DIR", str(data_dir))
    monkeypatch.delenv("OPENTALOS_EVAL_MAX_CONCURRENCY", raising=False)
    monkeypatch.delenv("OPENTALOS_EVAL_LLM_CONCURRENCY", raising=False)
    monkeypatch.delenv("AGENTEVAL_EXTERNAL_PI_TIMEOUT", raising=False)
    restored = ServiceSettings.from_environment()
    assert restored.max_concurrency == 4
    assert restored.llm_concurrency == 6
    assert restored.target_timeouts == {"pi": 600.0}

    await service.aclose()


async def test_resizable_limiter_wakes_waiters_when_capacity_increases() -> None:
    from agenteval.service import ResizableLimiter

    limiter = ResizableLimiter(1)
    started: list[str] = []
    gate = asyncio.Event()

    async def worker(name: str) -> None:
        async with limiter:
            started.append(name)
            await gate.wait()

    first = asyncio.create_task(worker("a"))
    await asyncio.sleep(0.05)
    second = asyncio.create_task(worker("b"))
    await asyncio.sleep(0.05)
    assert started == ["a"]
    await limiter.set_limit(2)
    await asyncio.sleep(0.05)
    assert started == ["a", "b"]
    gate.set()
    await asyncio.gather(first, second)
