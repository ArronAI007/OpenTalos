from pathlib import Path

import httpx
import pytest

import main as main_module
from control_plane import AgentRLControlPlane
from control_store import AgentRLControlStore
from tests.test_control_plane import FakeBackend, FakeEvaluator, FakeHarness


@pytest.fixture(autouse=True)
def _isolated_control_plane(tmp_path: Path, monkeypatch):
    store = AgentRLControlStore(tmp_path / "control.db")
    evaluator = FakeEvaluator()
    plane = AgentRLControlPlane(
        store,
        data_dir=tmp_path / "data",
        control_plane_url="http://test",
        harnesses={"agent_lightning": FakeHarness()},
        backends={"verl": FakeBackend()},
        evaluator=evaluator,
    )
    monkeypatch.setattr(main_module, "control_store", store)
    monkeypatch.setattr(main_module, "control_plane", plane)
    yield


async def test_capabilities_and_capture_routes() -> None:
    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        capabilities = await client.get("/capabilities")
        assert capabilities.status_code == 200
        assert capabilities.json()["harnesses"][0]["id"] == "agent_lightning"
        assert [
            item["id"] for item in capabilities.json()["capture_sources"]
        ] == ["opentalos", "external"]
        assert capabilities.json()["evaluation_worker"]["available"] is True
        assert "model_registry" in capabilities.json()

        created = await client.post(
            "/capture-runs",
            json={"harness": "agent_lightning", "name": "test"},
        )
        assert created.status_code == 201
        capture = created.json()
        assert capture["manifest"]["endpoint"].endswith(
            f"/capture-runs/{capture['id']}/episodes"
        )

        listed = await client.get("/capture-runs")
        assert listed.status_code == 200
        assert listed.json()["runs"][0]["id"] == capture["id"]

        evaluations = await client.get("/evaluations")
        assert evaluations.status_code == 200
        assert evaluations.json()["evaluations"] == []

        missing_evaluation = await client.patch(
            "/evaluations/missing/release",
            json={"status": "approved"},
        )
        assert missing_evaluation.status_code == 404

        releases = await client.get("/model-releases")
        assert releases.status_code == 200
        assert releases.json()["releases"] == []

        missing_release = await client.post(
            "/model-releases/missing/activate",
            params={"channel": "production"},
        )
        assert missing_release.status_code == 404


async def test_capture_episodes_endpoint_supports_get_list() -> None:
    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/capture-runs",
            json={"harness": "agent_lightning", "name": "browser-view"},
        )
        assert created.status_code == 201
        run_id = created.json()["id"]
        response = await client.get(f"/capture-runs/{run_id}/episodes")
        assert response.status_code == 200
        payload = response.json()
        assert payload["capture_run_id"] == run_id
        assert payload["episodes"] == []
        assert payload["capture_run"]["name"] == "browser-view"
        missing = await client.get("/capture-runs/missing/episodes")
        assert missing.status_code == 404


async def test_delete_capture_run_removes_record_and_episodes() -> None:
    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/capture-runs",
            json={"harness": "agent_lightning", "name": "to-delete"},
        )
        run_id = created.json()["id"]
        deleted = await client.delete(f"/capture-runs/{run_id}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert (await client.get(f"/capture-runs/{run_id}")).status_code == 404
        assert (await client.delete(f"/capture-runs/{run_id}")).status_code == 404


async def test_capture_source_traces_endpoint(monkeypatch) -> None:
    monkeypatch.setattr(
        main_module.control_plane,
        "list_capture_traces",
        lambda source, limit=100: [
            {"id": "trace-1", "title": "Demo", "subtitle": "OpenTalos", "source": source}
        ],
    )
    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/capture-sources/opentalos/traces")
        assert response.status_code == 200
        payload = response.json()
        assert payload["source"] == "opentalos"
        assert payload["traces"][0]["id"] == "trace-1"


async def test_local_capture_import_marks_run_completed_or_failed(monkeypatch) -> None:
    from domain import Episode, TraceStep

    episode = Episode(
        task_id="local-1",
        agent_id="opentalos",
        steps=[
            TraceStep(
                index=0,
                prompt_token_ids=[1],
                completion_token_ids=[2],
                final_reward=1.0,
            )
        ],
        final_reward=1.0,
    )
    monkeypatch.setattr(
        "local_capture.import_local_episodes",
        lambda harness, *, limit=5, trace_ids=None: [episode],
    )
    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/capture-runs",
            json={"harness": "opentalos", "name": "local-complete", "trace_ids": ["t1"]},
        )
        assert created.status_code == 201
        run_id = created.json()["id"]
        for _ in range(50):
            current = (await client.get(f"/capture-runs/{run_id}")).json()
            if current["status"] != "capturing":
                break
            import asyncio

            await asyncio.sleep(0.05)
        assert current["status"] == "completed"
        assert current["episode_count"] == 1

    monkeypatch.setattr(
        "local_capture.import_local_episodes",
        lambda harness, *, limit=5, trace_ids=None: [],
    )
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/capture-runs",
            json={"harness": "opentalos", "name": "local-empty", "trace_ids": ["t1"]},
        )
        run_id = created.json()["id"]
        for _ in range(50):
            current = (await client.get(f"/capture-runs/{run_id}")).json()
            if current["status"] != "capturing":
                break
            import asyncio

            await asyncio.sleep(0.05)
        assert current["status"] == "failed"
        assert "没有找到可导入的轨迹" in (current["error"] or "")
