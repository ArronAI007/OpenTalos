import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path

import httpx

from domain import Episode, TraceStep
from workers.areal_worker import ArealWorker, create_app as create_areal_app
from workers.verl_worker import VerlWorker, WorkerConfig, create_app


def _dataset(tmp_path: Path) -> tuple[Path, str]:
    episode = Episode(
        task_id="task-1",
        steps=[
            TraceStep(
                index=0,
                prompt_token_ids=[1, 2],
                completion_token_ids=[3],
                logprobs=[-0.1],
            )
        ],
        final_reward=0.75,
    )
    path = tmp_path / "dataset.jsonl"
    path.write_text(
        json.dumps(episode.model_dump(mode="json"), sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _request(dataset: Path, digest: str) -> dict:
    return {
        "job_id": "control-job",
        "dataset_path": str(dataset),
        "dataset_digest": digest,
        "schema": "opentalos-agentrl-job-v1",
        "harness": "agent_lightning",
        "backend": "verl",
        "algorithm": "grpo",
        "model": "Qwen/Qwen3-0.6B",
        "hyperparameters": {},
    }


async def test_worker_submit_status_cancel_and_bearer_auth(tmp_path: Path) -> None:
    dataset, digest = _dataset(tmp_path)
    config = WorkerConfig(
        data_dir=tmp_path / "worker",
        allow_simulation=True,
        token="worker-secret",
    )
    app = create_app(config=config)
    transport = httpx.ASGITransport(app=app)
    auth = {"Authorization": "Bearer worker-secret"}
    async with httpx.AsyncClient(transport=transport, base_url="http://worker") as client:
        unauthorized = await client.get("/health")
        assert unauthorized.status_code == 401

        submitted = await client.post(
            "/jobs",
            headers=auth,
            json=_request(dataset, digest),
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["id"]
        for _ in range(100):
            status = await client.get(f"/jobs/{job_id}", headers=auth)
            if status.json()["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(0.01)
        body = status.json()
        assert body["status"] == "completed"
        assert body["metrics"]["simulated"] is True
        assert body["artifacts"][0]["simulated"] is True


async def test_worker_rejects_digest_mismatch(tmp_path: Path) -> None:
    dataset, _ = _dataset(tmp_path)
    worker = VerlWorker(
        WorkerConfig(data_dir=tmp_path / "worker", allow_simulation=True)
    )
    app = create_app(worker=worker)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://worker") as client:
        response = await client.post(
            "/jobs",
            json=_request(dataset, "not-the-digest"),
        )
        assert response.status_code == 400
        assert "digest" in response.json()["detail"]


async def test_worker_cancel_marks_job_cancelled(tmp_path: Path) -> None:
    dataset, digest = _dataset(tmp_path)

    def blocking_runner(job):
        job.cancelled.wait(timeout=2)
        return {}

    worker = VerlWorker(
        WorkerConfig(
            data_dir=tmp_path / "worker",
            allow_simulation=True,
            token="token",
        ),
        runner=blocking_runner,
    )
    app = create_app(worker=worker)
    transport = httpx.ASGITransport(app=app)
    headers = {"Authorization": "Bearer token"}
    async with httpx.AsyncClient(transport=transport, base_url="http://worker") as client:
        submitted = await client.post(
            "/jobs", headers=headers, json=_request(dataset, digest)
        )
        job_id = submitted.json()["id"]
        for _ in range(50):
            status = await client.get(f"/jobs/{job_id}", headers=headers)
            if status.json()["status"] == "running":
                break
            await asyncio.sleep(0.01)
        cancelled = await client.post(
            f"/jobs/{job_id}/cancel", headers=headers
        )
        assert cancelled.json()["status"] == "cancelled"
        time.sleep(0.05)
        final = await client.get(f"/jobs/{job_id}", headers=headers)
        assert final.json()["status"] == "cancelled"


async def test_areal_worker_reports_async_metrics(tmp_path: Path) -> None:
    dataset, digest = _dataset(tmp_path)
    worker = ArealWorker(
        WorkerConfig(
            data_dir=tmp_path / "areal-worker",
            allow_simulation=True,
            backend_id="areal",
        )
    )
    app = create_areal_app(worker=worker)
    transport = httpx.ASGITransport(app=app)
    request = _request(dataset, digest)
    request["backend"] = "areal"
    async with httpx.AsyncClient(transport=transport, base_url="http://areal") as client:
        submitted = await client.post("/jobs", json=request)
        assert submitted.status_code == 202
        job_id = submitted.json()["id"]
        for _ in range(100):
            status = await client.get(f"/jobs/{job_id}")
            if status.json()["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(0.01)
        body = status.json()
        assert body["status"] == "completed"
        assert body["metrics"]["simulated"] is True
        assert body["metrics"]["policy_lag"] == 0.0
        assert body["metrics"]["queue_depth"] == 0


async def test_areal_worker_command_runner_writes_artifact(tmp_path: Path) -> None:
    dataset, digest = _dataset(tmp_path)
    script = (
        "import hashlib,json,pathlib,sys;"
        "args=sys.argv;"
        "out=pathlib.Path(args[args.index('--output-dir')+1]);"
        "artifact=out/'policy.bin';artifact.write_bytes(b'policy');"
        "sha=hashlib.sha256(b'policy').hexdigest();"
        "(out/'result.json').write_text(json.dumps({'metrics':{'policy_lag':0.03},"
        "'artifacts':[{'name':'policy','path':str(artifact),'sha256':sha}]}))"
    )
    worker = ArealWorker(
        WorkerConfig(
            data_dir=tmp_path / "areal-command-worker",
            command=(sys.executable, "-c", script),
            backend_id="areal",
        )
    )
    app = create_areal_app(worker=worker)
    transport = httpx.ASGITransport(app=app)
    request = _request(dataset, digest)
    request["backend"] = "areal"
    async with httpx.AsyncClient(transport=transport, base_url="http://areal") as client:
        submitted = await client.post("/jobs", json=request)
        job_id = submitted.json()["id"]
        for _ in range(200):
            status = await client.get(f"/jobs/{job_id}")
            if status.json()["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(0.01)
        body = status.json()
        assert body["status"] == "completed"
        assert body["metrics"]["policy_lag"] == 0.03
        assert body["artifacts"][0]["name"] == "policy"
