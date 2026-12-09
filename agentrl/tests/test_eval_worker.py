import asyncio
from pathlib import Path

import httpx

from tests.test_verl_worker import _dataset
from workers.eval_worker import EvalWorker, EvalWorkerConfig, create_app


async def test_eval_worker_produces_before_after_report(tmp_path: Path) -> None:
    dataset, digest = _dataset(tmp_path)
    worker = EvalWorker(
        EvalWorkerConfig(
            data_dir=tmp_path / "eval-worker",
            allow_simulation=True,
        )
    )
    app = create_app(worker=worker)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://eval") as client:
        submitted = await client.post(
            "/evals",
            json={
                "evaluation_id": "evaluation-1",
                "dataset_path": str(dataset),
                "dataset_digest": digest,
                "schema": "opentalos-agentrl-eval-v1",
                "harness": "agent_lightning",
                "training_job_id": "training-1",
                "baseline_model": "Qwen/Qwen3-0.6B",
                "candidate_model": None,
                "artifacts": [{"name": "policy", "path": "/tmp/policy"}],
                "hyperparameters": {"simulated_baseline_reward": 0.2},
            },
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["id"]
        for _ in range(100):
            status = await client.get(f"/evals/{job_id}")
            if status.json()["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(0.01)
        result = status.json()
        assert result["status"] == "completed"
        assert result["metrics"]["delta"] == 0.55
        assert result["metrics"]["simulated"] is True
        assert result["cases"][0]["task_id"] == "task-1"
