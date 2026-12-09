"""Minimal verl worker implementing the AgentRL remote-worker contract.

The worker validates the immutable JSONL dataset, materializes a bounded job
directory, and launches a caller-supplied verl training command. A clearly
marked simulation mode is available for local control-plane smoke tests.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import signal
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from domain import Episode


TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
BACKEND_LABELS = {"verl": "verl", "areal": "AReaL"}


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else default


@dataclass(frozen=True)
class WorkerConfig:
    data_dir: Path
    command: tuple[str, ...] = ()
    allow_simulation: bool = False
    token: str | None = None
    max_dataset_bytes: int = 2 * 1024 * 1024 * 1024
    backend_id: str = "verl"

    @classmethod
    def from_env(cls, backend_id: str = "verl") -> "WorkerConfig":
        prefix = backend_id.upper()
        raw_command = _env(f"AGENTRL_{prefix}_COMMAND")
        return cls(
            data_dir=Path(
                _env(f"AGENTRL_{prefix}_WORKER_DATA_DIR")
                or f".data/{backend_id}-worker"
            ),
            command=tuple(shlex.split(raw_command)) if raw_command else (),
            allow_simulation=_env(f"AGENTRL_{prefix}_ALLOW_SIMULATION") == "1",
            token=_env(f"AGENTRL_{prefix}_WORKER_TOKEN"),
            max_dataset_bytes=int(
                _env(f"AGENTRL_{prefix}_MAX_DATASET_BYTES")
                or str(2 * 1024 * 1024 * 1024)
            ),
            backend_id=backend_id,
        )


class WorkerJobRequest(BaseModel):
    job_id: str
    dataset_path: str
    dataset_digest: str
    job_schema: str = Field(alias="schema", serialization_alias="schema")
    harness: str
    backend: str
    algorithm: str
    model: str
    hyperparameters: dict[str, Any] = Field(default_factory=dict)


@dataclass
class WorkerJob:
    id: str
    request: WorkerJobRequest
    work_dir: Path
    output_dir: Path
    status: str = "queued"
    metrics: dict[str, Any] = field(default_factory=dict)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    cancelled: threading.Event = field(default_factory=threading.Event)
    process: subprocess.Popen[str] | None = None

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "metrics": self.metrics,
            "artifacts": self.artifacts,
            "error": self.error,
        }


class VerlWorker:
    def __init__(
        self,
        config: WorkerConfig,
        *,
        runner: Callable[[WorkerJob], dict[str, Any]] | None = None,
    ) -> None:
        if config.backend_id not in BACKEND_LABELS:
            raise ValueError(f"unsupported training backend: {config.backend_id}")
        if not config.command and not config.allow_simulation and runner is None:
            raise ValueError(
                f"set AGENTRL_{config.backend_id.upper()}_COMMAND or explicitly "
                f"enable AGENTRL_{config.backend_id.upper()}_ALLOW_SIMULATION=1"
            )
        self.config = config
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        self._runner = runner
        self._jobs: dict[str, WorkerJob] = {}
        self._lock = threading.Lock()

    @property
    def mode(self) -> str:
        if self._runner is not None:
            return "injected"
        return "command" if self.config.command else "simulation"

    def health(self) -> dict[str, Any]:
        with self._lock:
            active = sum(
                job.status in {"queued", "running"} for job in self._jobs.values()
            )
        return {
            "status": "ok",
            "backend": self.config.backend_id,
            "mode": self.mode,
            "active_jobs": active,
            "artifact_contract": "content-addressed-sha256",
            "cancel": True,
        }

    def submit(self, request: WorkerJobRequest) -> dict[str, Any]:
        if request.job_schema != "opentalos-agentrl-job-v1":
            raise ValueError("unsupported job schema")
        if request.backend != self.config.backend_id:
            raise ValueError(
                f"this worker only accepts {self.config.backend_id} jobs"
            )
        dataset_path = Path(request.dataset_path)
        if not dataset_path.is_file():
            raise ValueError("dataset_path is not a readable file")
        size = dataset_path.stat().st_size
        if size > self.config.max_dataset_bytes:
            raise ValueError("dataset exceeds worker size limit")
        digest = _file_sha256(dataset_path)
        if digest != request.dataset_digest:
            raise ValueError("dataset digest does not match the submitted manifest")
        episode_count, step_count, mean_reward = validate_dataset(
            dataset_path, expected_digest=digest
        )

        worker_id = f"{self.config.backend_id}-{uuid.uuid4().hex}"
        work_dir = self.config.data_dir / "jobs" / worker_id
        output_dir = work_dir / "output"
        work_dir.mkdir(parents=True, exist_ok=False)
        output_dir.mkdir()
        manifest = {
            **request.model_dump(mode="json"),
            "worker_id": worker_id,
            "dataset_episode_count": episode_count,
            "dataset_step_count": step_count,
            "dataset_mean_reward": mean_reward,
        }
        _write_json(work_dir / "job-manifest.json", manifest)
        job = WorkerJob(
            id=worker_id,
            request=request,
            work_dir=work_dir,
            output_dir=output_dir,
        )
        with self._lock:
            self._jobs[worker_id] = job
        thread = threading.Thread(
            target=self._run,
            args=(job, episode_count, step_count, mean_reward),
            daemon=True,
            name=f"agentrl-{self.config.backend_id}-{worker_id}",
        )
        thread.start()
        return job.public()

    def status(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.public() if job is not None else None

    def cancel(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status in TERMINAL_STATUSES:
                return job.public()
            job.cancelled.set()
            process = job.process
        if process is not None and process.poll() is None:
            _terminate_process_group(process)
        with self._lock:
            if job.status not in TERMINAL_STATUSES:
                job.status = "cancelled"
                job.metrics = {
                    **job.metrics,
                    "cancelled_at": time.time(),
                }
            return job.public()

    def _run(
        self,
        job: WorkerJob,
        episode_count: int,
        step_count: int,
        mean_reward: float,
    ) -> None:
        with self._lock:
            if job.cancelled.is_set():
                job.status = "cancelled"
                return
            job.status = "running"
            job.metrics = {
                "dataset_episode_count": episode_count,
                "dataset_step_count": step_count,
                "dataset_mean_reward": mean_reward,
            }
            if self.config.backend_id == "areal":
                job.metrics.update(
                    {
                        "policy_lag": 0.0,
                        "stale_rollout_ratio": 0.0,
                        "queue_depth": 0,
                        "environment_failures": 0,
                    }
                )
        try:
            if self._runner is not None:
                result = self._runner(job)
            elif self.config.command:
                result = self._run_command(job)
            else:
                result = self._run_simulation(job, episode_count, step_count, mean_reward)
            if job.cancelled.is_set():
                with self._lock:
                    job.status = "cancelled"
                return
            metrics = result.get("metrics")
            artifacts = result.get("artifacts")
            with self._lock:
                if isinstance(metrics, dict):
                    job.metrics = {**job.metrics, **metrics}
                if isinstance(artifacts, list):
                    job.artifacts = [
                        item for item in artifacts if isinstance(item, dict)
                    ]
                job.status = "completed"
        except Exception as error:  # noqa: BLE001 - worker must report failures
            with self._lock:
                if job.cancelled.is_set():
                    job.status = "cancelled"
                else:
                    job.status = "failed"
                    job.error = str(error)

    def _run_command(self, job: WorkerJob) -> dict[str, Any]:
        manifest_path = job.work_dir / "job-manifest.json"
        command = [
            *self.config.command,
            "--dataset-path",
            job.request.dataset_path,
            "--output-dir",
            str(job.output_dir),
            "--job-manifest",
            str(manifest_path),
        ]
        process = subprocess.Popen(
            command,
            cwd=job.work_dir,
            text=True,
            start_new_session=True,
        )
        with self._lock:
            job.process = process
        while process.poll() is None:
            if job.cancelled.wait(0.25):
                _terminate_process_group(process)
                raise RuntimeError("training command cancelled")
        if process.returncode != 0:
            raise RuntimeError(f"training command exited with {process.returncode}")
        result_path = job.output_dir / "result.json"
        if not result_path.is_file():
            raise RuntimeError("training command did not write output/result.json")
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"invalid result.json: {error}") from error
        if not isinstance(result, dict):
            raise RuntimeError("result.json must be a JSON object")
        return result

    def _run_simulation(
        self,
        job: WorkerJob,
        episode_count: int,
        step_count: int,
        mean_reward: float,
    ) -> dict[str, Any]:
        if job.cancelled.wait(0.05):
            return {}
        artifact_path = job.output_dir / "training-plan.json"
        _write_json(
            artifact_path,
            {
                "simulated": True,
                "backend": self.config.backend_id,
                "model": job.request.model,
                "algorithm": job.request.algorithm,
                "dataset_episode_count": episode_count,
                "dataset_step_count": step_count,
            },
        )
        return {
            "metrics": {
                "simulated": True,
                "reward": mean_reward,
                "reward_source": "captured_outcome",
            },
            "artifacts": [
                {
                    "name": "training-plan",
                    "path": str(artifact_path),
                    "sha256": _file_sha256(artifact_path),
                    "simulated": True,
                }
            ],
        }


def validate_dataset(
    path: Path, *, expected_digest: str
) -> tuple[int, int, float]:
    digest = hashlib.sha256()
    episode_count = 0
    step_count = 0
    reward_sum = 0.0
    with path.open("rb") as handle:
        for line_number, raw in enumerate(handle, start=1):
            digest.update(raw)
            if not raw.strip():
                continue
            try:
                payload = json.loads(raw)
                episode = Episode.model_validate(payload)
            except (json.JSONDecodeError, ValueError) as error:
                raise ValueError(
                    f"dataset line {line_number} is not a canonical episode: {error}"
                ) from error
            episode_count += 1
            step_count += len(episode.steps)
            reward_sum += float(episode.final_reward or 0.0)
    actual_digest = digest.hexdigest()
    if actual_digest != expected_digest:
        raise ValueError("dataset changed while it was being validated")
    if episode_count == 0:
        raise ValueError("dataset has no episodes")
    return episode_count, step_count, reward_sum / episode_count


def create_app(
    *,
    config: WorkerConfig | None = None,
    worker: VerlWorker | None = None,
) -> FastAPI:
    worker = worker or VerlWorker(config or WorkerConfig.from_env())
    label = BACKEND_LABELS.get(worker.config.backend_id, worker.config.backend_id)
    app = FastAPI(title=f"OpenTalos {label} Worker")
    app.state.worker = worker

    def authorize(authorization: str | None) -> None:
        expected = worker.config.token
        if expected is None:
            return
        if authorization != f"Bearer {expected}":
            raise HTTPException(401, "invalid worker token")

    @app.get("/health")
    async def health(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        authorize(authorization)
        return worker.health()

    @app.post("/jobs", status_code=202)
    async def submit(
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        authorize(authorization)
        try:
            payload = await request.json()
            job = WorkerJobRequest.model_validate(payload)
            return worker.submit(job)
        except (ValueError, json.JSONDecodeError) as error:
            raise HTTPException(400, str(error)) from error

    @app.get("/jobs/{job_id}")
    async def status(
        job_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        authorize(authorization)
        job = worker.status(job_id)
        if job is None:
            raise HTTPException(404, "job not found")
        return job

    @app.post("/jobs/{job_id}/cancel")
    async def cancel(
        job_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        authorize(authorization)
        job = worker.cancel(job_id)
        if job is None:
            raise HTTPException(404, "job not found")
        return job

    return app


def _terminate_process_group(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            pass


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def main() -> None:
    import uvicorn

    config = WorkerConfig.from_env("verl")
    uvicorn.run(
        create_app(config=config),
        host=_env("AGENTRL_VERL_WORKER_HOST") or "127.0.0.1",
        port=int(_env("AGENTRL_VERL_WORKER_PORT") or "8421"),
    )


if __name__ == "__main__":
    main()
