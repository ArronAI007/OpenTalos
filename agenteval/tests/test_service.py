from __future__ import annotations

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
    ReplyScore,
    ToolScore,
    TurnResult,
)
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
    calls: list[tuple[str, str, Path]] = []

    def fake_inspect_run(
        task: EvalTask,
        *,
        base_url: str,
        log_dir: Path,
    ) -> EvalRun:
        calls.append((task.id, base_url, log_dir))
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
        )
    ]
    assert (settings.data_dir / "reports" / f"run-{run_id}.json").is_file()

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
    service = _service(tmp_path)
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
