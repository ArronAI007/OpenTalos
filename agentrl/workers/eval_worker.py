"""Minimal AgentRL evaluation worker with a command and simulation runner."""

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


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else default


@dataclass(frozen=True)
class EvalWorkerConfig:
    data_dir: Path
    command: tuple[str, ...] = ()
    allow_simulation: bool = False
    token: str | None = None
    max_dataset_bytes: int = 2 * 1024 * 1024 * 1024

    @classmethod
    def from_env(cls) -> "EvalWorkerConfig":
        raw_command = _env("AGENTRL_EVAL_COMMAND")
        return cls(
            data_dir=Path(_env("AGENTRL_EVAL_WORKER_DATA_DIR") or ".data/eval-worker"),
            command=tuple(shlex.split(raw_command)) if raw_command else (),
            allow_simulation=_env("AGENTRL_EVAL_ALLOW_SIMULATION") == "1",
            token=_env("AGENTRL_EVAL_WORKER_TOKEN"),
            max_dataset_bytes=int(
                _env("AGENTRL_EVAL_MAX_DATASET_BYTES") or str(2 * 1024 * 1024 * 1024)
            ),
        )


class EvalWorkerRequest(BaseModel):
    evaluation_id: str
    dataset_path: str
    dataset_digest: str
    job_schema: str = Field(alias="schema", serialization_alias="schema")
    harness: str
    training_job_id: str
    baseline_model: str
    candidate_model: str | None = None
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    hyperparameters: dict[str, Any] = Field(default_factory=dict)


@dataclass
class EvalWorkerJob:
    id: str
    request: EvalWorkerRequest
    work_dir: Path
    output_dir: Path
    status: str = "queued"
    metrics: dict[str, Any] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    cancelled: threading.Event = field(default_factory=threading.Event)
    process: subprocess.Popen[str] | None = None

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "metrics": self.metrics,
            "cases": self.cases,
            "artifacts": self.artifacts,
            "error": self.error,
        }


class EvalWorker:
    def __init__(
        self,
        config: EvalWorkerConfig,
        *,
        runner: Callable[[EvalWorkerJob], dict[str, Any]] | None = None,
    ) -> None:
        if not config.command and not config.allow_simulation and runner is None:
            raise ValueError(
                "set AGENTRL_EVAL_COMMAND or explicitly enable "
                "AGENTRL_EVAL_ALLOW_SIMULATION=1"
            )
        self.config = config
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        self._runner = runner
        self._jobs: dict[str, EvalWorkerJob] = {}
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
            "worker": "evaluation",
            "mode": self.mode,
            "active_jobs": active,
        }

    def submit(self, request: EvalWorkerRequest) -> dict[str, Any]:
        if request.job_schema != "opentalos-agentrl-eval-v1":
            raise ValueError("unsupported evaluation schema")
        dataset_path = Path(request.dataset_path)
        if not dataset_path.is_file():
            raise ValueError("dataset_path is not a readable file")
        if dataset_path.stat().st_size > self.config.max_dataset_bytes:
            raise ValueError("dataset exceeds worker size limit")
        digest = _file_sha256(dataset_path)
        if digest != request.dataset_digest:
            raise ValueError("dataset digest does not match the submitted manifest")
        episodes = _load_episodes(dataset_path)
        if _file_sha256(dataset_path) != digest:
            raise ValueError("dataset changed while it was being validated")

        worker_id = f"eval-{uuid.uuid4().hex}"
        work_dir = self.config.data_dir / "jobs" / worker_id
        output_dir = work_dir / "output"
        work_dir.mkdir(parents=True, exist_ok=False)
        output_dir.mkdir()
        manifest = {
            **request.model_dump(mode="json", by_alias=True),
            "worker_id": worker_id,
            "episode_count": len(episodes),
        }
        _write_json(work_dir / "evaluation-manifest.json", manifest)
        job = EvalWorkerJob(
            id=worker_id,
            request=request,
            work_dir=work_dir,
            output_dir=output_dir,
        )
        with self._lock:
            self._jobs[worker_id] = job
        threading.Thread(
            target=self._run,
            args=(job, episodes),
            daemon=True,
            name=f"agentrl-eval-{worker_id}",
        ).start()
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
            return job.public()

    def _run(self, job: EvalWorkerJob, episodes: list[Episode]) -> None:
        with self._lock:
            if job.cancelled.is_set():
                job.status = "cancelled"
                return
            job.status = "running"
            job.metrics = {"episode_count": len(episodes)}
        try:
            if self._runner is not None:
                result = self._runner(job)
            elif self.config.command:
                result = self._run_command(job)
            else:
                result = self._run_simulation(job, episodes)
            if job.cancelled.is_set():
                with self._lock:
                    job.status = "cancelled"
                return
            with self._lock:
                if isinstance(result.get("metrics"), dict):
                    job.metrics = {**job.metrics, **result["metrics"]}
                if isinstance(result.get("cases"), list):
                    job.cases = [
                        item for item in result["cases"] if isinstance(item, dict)
                    ]
                if isinstance(result.get("artifacts"), list):
                    job.artifacts = [
                        item for item in result["artifacts"] if isinstance(item, dict)
                    ]
                job.status = "completed"
        except Exception as error:  # noqa: BLE001 - worker must report failures
            with self._lock:
                if job.cancelled.is_set():
                    job.status = "cancelled"
                else:
                    job.status = "failed"
                    job.error = str(error)

    def _run_command(self, job: EvalWorkerJob) -> dict[str, Any]:
        manifest_path = job.work_dir / "evaluation-manifest.json"
        process = subprocess.Popen(
            [
                *self.config.command,
                "--dataset-path",
                job.request.dataset_path,
                "--output-dir",
                str(job.output_dir),
                "--evaluation-manifest",
                str(manifest_path),
            ],
            cwd=job.work_dir,
            text=True,
            start_new_session=True,
        )
        with self._lock:
            job.process = process
        while process.poll() is None:
            if job.cancelled.wait(0.25):
                _terminate_process_group(process)
                raise RuntimeError("evaluation command cancelled")
        if process.returncode != 0:
            raise RuntimeError(f"evaluation command exited with {process.returncode}")
        result_path = job.output_dir / "result.json"
        if not result_path.is_file():
            raise RuntimeError("evaluation command did not write output/result.json")
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"invalid result.json: {error}") from error
        if not isinstance(result, dict):
            raise RuntimeError("result.json must be a JSON object")
        return result

    def _run_simulation(
        self,
        job: EvalWorkerJob,
        episodes: list[Episode],
    ) -> dict[str, Any]:
        if job.cancelled.wait(0.05):
            return {}
        baseline_reward = float(
            job.request.hyperparameters.get("simulated_baseline_reward", 0.0)
        )
        cases = [
            {
                "task_id": episode.task_id,
                "episode_id": episode.id,
                "baseline_reward": baseline_reward,
                "candidate_reward": episode.final_reward,
            }
            for episode in episodes
        ]
        candidate_reward = sum(
            float(episode.final_reward or 0.0) for episode in episodes
        ) / len(episodes)
        pass_rate = sum(
            float(episode.final_reward or 0.0) > baseline_reward
            for episode in episodes
        ) / len(episodes)
        artifact_path = job.output_dir / "evaluation-report.json"
        _write_json(
            artifact_path,
            {
                "simulated": True,
                "metrics": {
                    "baseline_reward": baseline_reward,
                    "candidate_reward": candidate_reward,
                    "delta": candidate_reward - baseline_reward,
                    "pass_rate": pass_rate,
                },
                "cases": cases,
            },
        )
        return {
            "metrics": {
                "simulated": True,
                "baseline_reward": baseline_reward,
                "candidate_reward": candidate_reward,
                "delta": candidate_reward - baseline_reward,
                "pass_rate": pass_rate,
            },
            "cases": cases,
            "artifacts": [
                {
                    "name": "evaluation-report",
                    "path": str(artifact_path),
                    "sha256": _file_sha256(artifact_path),
                    "simulated": True,
                }
            ],
        }


def create_app(
    *,
    config: EvalWorkerConfig | None = None,
    worker: EvalWorker | None = None,
) -> FastAPI:
    worker = worker or EvalWorker(config or EvalWorkerConfig.from_env())
    app = FastAPI(title="OpenTalos AgentRL Evaluation Worker")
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

    @app.post("/evals", status_code=202)
    async def submit(
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        authorize(authorization)
        try:
            payload = await request.json()
            job = EvalWorkerRequest.model_validate(payload)
            return worker.submit(job)
        except (ValueError, json.JSONDecodeError) as error:
            raise HTTPException(400, str(error)) from error

    @app.get("/evals/{job_id}")
    async def status(
        job_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        authorize(authorization)
        job = worker.status(job_id)
        if job is None:
            raise HTTPException(404, "evaluation not found")
        return job

    @app.post("/evals/{job_id}/cancel")
    async def cancel(
        job_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        authorize(authorization)
        job = worker.cancel(job_id)
        if job is None:
            raise HTTPException(404, "evaluation not found")
        return job

    return app


def _load_episodes(path: Path) -> list[Episode]:
    episodes: list[Episode] = []
    with path.open("rb") as handle:
        for line_number, raw in enumerate(handle, start=1):
            if not raw.strip():
                continue
            try:
                episodes.append(Episode.model_validate(json.loads(raw)))
            except (json.JSONDecodeError, ValueError) as error:
                raise ValueError(
                    f"dataset line {line_number} is invalid: {error}"
                ) from error
    if not episodes:
        raise ValueError("dataset has no episodes")
    return episodes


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

    uvicorn.run(
        create_app(config=EvalWorkerConfig.from_env()),
        host=_env("AGENTRL_EVAL_WORKER_HOST") or "127.0.0.1",
        port=int(_env("AGENTRL_EVAL_WORKER_PORT") or "8422"),
    )


if __name__ == "__main__":
    main()
