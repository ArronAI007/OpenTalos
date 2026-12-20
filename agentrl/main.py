"""AgentRL control plane plus the optional local SFT/GRPO demonstration."""
import asyncio
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from control_plane import AgentRLControlError, AgentRLControlPlane
from control_store import AgentRLControlStore
from domain import (
    CaptureRunRequest,
    DatasetBuildRequest,
    EpisodeBatch,
    EvaluationJobRequest,
    EvaluationReleaseRequest,
    TrainingJobRequest,
)
from store import RunStore

_REPO_ROOT = Path(__file__).resolve().parent
_DATA_DIR = Path(os.environ.get("AGENTRL_DATA_DIR", _REPO_ROOT / ".data"))
_MAX_SAMPLES = 50
_MAX_STEPS = 50

store = RunStore(_DATA_DIR / "agentrl.db")
control_store = AgentRLControlStore(_DATA_DIR / "agentrl-control.db")
control_plane = AgentRLControlPlane(
    control_store,
    data_dir=_DATA_DIR / "control",
)

app = FastAPI()
# 与 apps/api/main.py 同款约定：CORS_ORIGINS 由 scripts/start.sh 按 web 端口导出，
# 独立跑（不经 start.sh）时默认放行 :3000。
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",")
        if origin.strip()
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)


class CreateRunRequest(BaseModel):
    sft_samples: int = Field(ge=1, le=_MAX_SAMPLES)
    sft_steps: int = Field(ge=1, le=_MAX_STEPS)
    grpo_samples: int = Field(ge=1, le=_MAX_SAMPLES)
    grpo_steps: int = Field(ge=1, le=_MAX_STEPS)


def run_training_job(
    config: dict,
    *,
    on_metric,
    model_loader=None,
) -> dict:
    """Import the heavy local demo only when that legacy endpoint is used."""
    from training import run_training_job as execute

    kwargs = {"on_metric": on_metric}
    if model_loader is not None:
        kwargs["model_loader"] = model_loader
    return execute(config, **kwargs)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


def _execute_in_background(run_id: str, config: dict) -> None:
    try:
        result = run_training_job(
            config,
            on_metric=lambda phase, _step, value: store.append_metric(run_id, phase, value),
        )
        store.update_run(run_id, status="completed", result=result["comparisons"])
    except Exception as exc:  # noqa: BLE001 - 失败要落库给前端看，不能让后台线程静默吞掉
        store.update_run(run_id, status="failed", error=str(exc))


@app.post("/runs")
async def create_run(request: CreateRunRequest) -> dict:
    config = request.model_dump()
    run = store.create_run(config)
    asyncio.create_task(asyncio.to_thread(_execute_in_background, run["id"], config))
    return run


@app.get("/runs")
async def list_runs() -> dict:
    return {"runs": store.list_runs()}


@app.get("/runs/{run_id}")
async def get_run(run_id: str) -> dict:
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run


@app.delete("/runs/{run_id}", status_code=204)
async def delete_run(run_id: str) -> None:
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    if run["status"] == "running":
        raise HTTPException(409, "run is still in progress")
    store.delete_run(run_id)


def _control_error(error: AgentRLControlError) -> HTTPException:
    return HTTPException(error.status_code, str(error))


@app.get("/capabilities")
async def capabilities() -> dict:
    return control_plane.capabilities().model_dump(mode="json")


@app.get("/capture-sources/{source}/traces")
async def list_capture_source_traces(
    source: str,
    limit: int = 100,
    agent: str | None = None,
) -> dict:
    try:
        if agent:
            traces = await asyncio.to_thread(
                control_plane.list_capture_traces,
                source,
                limit=max(1, min(limit, 250)),
                agent=agent,
            )
        else:
            traces = await asyncio.to_thread(
                control_plane.list_capture_traces,
                source,
                limit=max(1, min(limit, 250)),
            )
    except AgentRLControlError as error:
        raise _control_error(error) from error
    return {"source": source, "traces": traces}


@app.post("/capture-runs", status_code=201)
async def create_capture_run(request: CaptureRunRequest) -> dict:
    try:
        return control_plane.create_capture_run(request)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.get("/capture-runs")
async def list_capture_runs() -> dict:
    return {"runs": control_store.list_capture_runs()}


@app.get("/capture-runs/{run_id}")
async def get_capture_run(run_id: str) -> dict:
    run = control_store.get_capture_run(run_id)
    if run is None:
        raise HTTPException(404, "capture run not found")
    return run


@app.post("/capture-runs/{run_id}/episodes")
async def ingest_episodes(run_id: str, batch: EpisodeBatch) -> dict:
    try:
        count = control_plane.ingest_episodes(run_id, batch.episodes)
    except AgentRLControlError as error:
        raise _control_error(error) from error
    return {"accepted": len(batch.episodes), "episode_count": count}


@app.get("/capture-runs/{run_id}/episodes")
async def list_capture_run_episodes(run_id: str, limit: int = 100) -> dict:
    """Browser-friendly view of the POST ingestion endpoint."""
    run = control_store.get_capture_run(run_id)
    if run is None:
        raise HTTPException(404, "capture run not found")
    episodes = control_store.list_episodes(
        capture_run_id=run_id,
        limit=max(1, min(limit, 1000)),
    )
    return {
        "capture_run_id": run_id,
        "capture_run": {
            "id": run["id"],
            "name": run["name"],
            "status": run["status"],
            "episode_count": run["episode_count"],
        },
        "episodes": episodes,
    }


@app.delete("/capture-runs/{run_id}")
async def delete_capture_run(run_id: str) -> dict:
    if not control_plane.delete_capture_run(run_id):
        raise HTTPException(404, "capture run not found")
    return {"deleted": True, "id": run_id}


@app.post("/capture-runs/{run_id}/complete")
async def complete_capture_run(run_id: str) -> dict:
    try:
        return control_plane.complete_capture(run_id)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.get("/episodes")
async def list_episodes(
    capture_run_id: str | None = None,
    limit: int = 100,
) -> dict:
    return {
        "episodes": control_store.list_episodes(
            capture_run_id=capture_run_id,
            limit=max(1, min(limit, 1000)),
        )
    }


@app.get("/datasets")
async def list_datasets() -> dict:
    return {"datasets": control_store.list_datasets()}


@app.post("/datasets", status_code=201)
async def build_dataset(request: DatasetBuildRequest) -> dict:
    try:
        return control_plane.build_dataset(request)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.get("/training-jobs")
async def list_training_jobs() -> dict:
    return {"jobs": control_plane.list_training_jobs()}


@app.post("/training-jobs", status_code=201)
async def create_training_job(request: TrainingJobRequest) -> dict:
    try:
        return control_plane.create_training_job(request)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.get("/training-jobs/{job_id}")
async def get_training_job(job_id: str) -> dict:
    try:
        return control_plane.refresh_job(job_id)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.post("/training-jobs/{job_id}/cancel")
async def cancel_training_job(job_id: str) -> dict:
    try:
        return control_plane.cancel_job(job_id)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.get("/evaluations")
async def list_evaluations() -> dict:
    return {"evaluations": control_plane.list_evaluations()}


@app.post("/evaluations", status_code=201)
async def create_evaluation(request: EvaluationJobRequest) -> dict:
    try:
        return control_plane.create_evaluation(request)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.get("/evaluations/{evaluation_id}")
async def get_evaluation(evaluation_id: str) -> dict:
    try:
        return control_plane.refresh_evaluation(evaluation_id)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.post("/evaluations/{evaluation_id}/cancel")
async def cancel_evaluation(evaluation_id: str) -> dict:
    try:
        return control_plane.cancel_evaluation(evaluation_id)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.patch("/evaluations/{evaluation_id}/release")
async def release_evaluation(
    evaluation_id: str,
    request: EvaluationReleaseRequest,
) -> dict:
    try:
        return control_plane.release_evaluation(evaluation_id, request)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.get("/model-releases")
async def list_model_releases() -> dict:
    return {"releases": control_plane.list_model_releases()}


@app.post("/model-releases/{label}/activate")
async def activate_model_release(
    label: str,
    channel: str = "production",
) -> dict:
    try:
        return control_plane.activate_model_release(label, channel)
    except AgentRLControlError as error:
        raise _control_error(error) from error


@app.get("/model-releases/{label}/verify")
async def verify_model_release(label: str) -> dict:
    try:
        return control_plane.verify_model_release(label)
    except AgentRLControlError as error:
        raise _control_error(error) from error
