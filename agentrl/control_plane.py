"""AgentRL control-plane orchestration independent of GPU frameworks."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from adapters.agent_lightning import AgentLightningAdapter, RLLMHarnessAdapter
from adapters.remote_backend import RemoteBackendError, RemoteTrainingBackend
from adapters.remote_evaluation import (
    RemoteEvaluationError,
    RemoteEvaluationWorker,
)
from control_store import AgentRLControlStore
from domain import (
    BackendId,
    CapabilitiesResponse,
    CaptureRunRequest,
    DatasetBuildRequest,
    Episode,
    EvaluationJobRequest,
    EvaluationReleaseRequest,
    HarnessId,
    TrainingJobRequest,
)
from security import redact_value, serialized_episode


class AgentRLControlError(RuntimeError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class AgentRLControlPlane:
    def __init__(
        self,
        store: AgentRLControlStore,
        *,
        data_dir: Path,
        control_plane_url: str | None = None,
        harnesses: dict[str, Any] | None = None,
        backends: dict[str, Any] | None = None,
        evaluator: Any | None = None,
    ) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self.control_plane_url = (
            control_plane_url
            or os.environ.get("AGENTRL_PUBLIC_URL")
            or "http://localhost:8420"
        )
        self.harnesses = harnesses or {
            "agent_lightning": AgentLightningAdapter(),
            "rllm": RLLMHarnessAdapter(),
        }
        self.backends = backends or {
            "verl": RemoteTrainingBackend("verl"),
            "areal": RemoteTrainingBackend("areal"),
        }
        self.evaluator = evaluator or RemoteEvaluationWorker()

    def capabilities(self) -> CapabilitiesResponse:
        harnesses = [adapter.capability for adapter in self.harnesses.values()]
        backends = [adapter.capability for adapter in self.backends.values()]
        supported_pairs = [
            {"harness": harness.id, "backend": backend.id}
            for harness in harnesses
            if harness.available
            for backend in backends
            if backend.available
        ]
        return CapabilitiesResponse(
            harnesses=harnesses,
            backends=backends,
            supported_pairs=supported_pairs,
            evaluation_worker=self.evaluator.capability,
        )

    def create_capture_run(self, request: CaptureRunRequest) -> dict[str, Any]:
        adapter = self._harness(request.harness)
        config = redact_value(request.model_dump(mode="json"))
        # The adapter manifest contains the endpoint, so create the stable ID first.
        capture_id = self.store.create_capture_run(
            harness=request.harness,
            name=request.name,
            config=config,
            manifest={},
        )["id"]
        manifest = adapter.capture_manifest(
            capture_run_id=capture_id,
            control_plane_url=self.control_plane_url,
            request=config,
        )
        run = self.store.update_capture_manifest(capture_id, manifest)
        if run is None:
            raise AgentRLControlError("capture run could not be created", 500)
        return run

    def ingest_episodes(self, run_id: str, episodes: list[Episode]) -> int:
        run = self.store.get_capture_run(run_id)
        if run is None:
            raise AgentRLControlError("capture run not found", 404)
        if run["status"] != "capturing":
            raise AgentRLControlError("capture run is not accepting episodes", 409)
        payload: list[dict[str, Any]] = []
        for episode in episodes:
            payload.append(serialized_episode(episode))
        return self.store.add_episodes(run_id, payload)

    def complete_capture(self, run_id: str) -> dict[str, Any]:
        run = self.store.complete_capture_run(run_id)
        if run is None:
            raise AgentRLControlError("capture run not found", 404)
        return run

    def build_dataset(self, request: DatasetBuildRequest) -> dict[str, Any]:
        if request.capture_run_id:
            capture = self.store.get_capture_run(request.capture_run_id)
            if capture is None:
                raise AgentRLControlError("capture run not found", 404)
            episodes = self.store.list_episodes(
                capture_run_id=request.capture_run_id,
                limit=100000,
            )
            harness = capture["harness"]
        else:
            episodes = self.store.get_episodes_by_ids(request.episode_ids)
            if not episodes:
                raise AgentRLControlError("no episodes selected", 400)
            harness = "mixed"
        if not episodes:
            raise AgentRLControlError("capture run has no trainable episodes", 409)

        directory = self.data_dir / "datasets"
        directory.mkdir(parents=True, exist_ok=True)
        dataset_id = hashlib.sha256(
            "\n".join(sorted(episode["digest"] for episode in episodes)).encode()
        ).hexdigest()[:20]
        path = directory / f"{dataset_id}.jsonl"
        _atomic_write_lines(path, episodes)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return self.store.create_dataset(
            name=request.name,
            harness=harness,
            episodes=episodes,
            digest=digest,
            path=path,
            manifest={
                "schema": "opentalos-agentrl-dataset-v1",
                "episode_ids": [episode["id"] for episode in episodes],
                "source_capture_run_id": request.capture_run_id,
                "digest": digest,
            },
        )

    def create_training_job(self, request: TrainingJobRequest) -> dict[str, Any]:
        capabilities = self.capabilities()
        harness = next(
            (item for item in capabilities.harnesses if item.id == request.harness),
            None,
        )
        backend_capability = next(
            (item for item in capabilities.backends if item.id == request.backend),
            None,
        )
        if harness is None or not harness.available:
            raise AgentRLControlError(
                f"harness {request.harness} is unavailable", 409
            )
        if backend_capability is None or not backend_capability.available:
            raise AgentRLControlError(
                f"backend {request.backend} is unavailable", 409
            )
        dataset = self.store.get_dataset(request.dataset_id)
        if dataset is None:
            raise AgentRLControlError("dataset not found", 404)
        if dataset["harness"] != request.harness:
            raise AgentRLControlError(
                f"dataset harness {dataset['harness']} does not match "
                f"requested harness {request.harness}",
                409,
            )

        manifest = {
            "schema": "opentalos-agentrl-job-v1",
            "harness": request.harness,
            "backend": request.backend,
            "algorithm": request.algorithm,
            "model": request.model,
            "dataset_id": dataset["id"],
            "dataset_digest": dataset["digest"],
            "hyperparameters": redact_value(request.hyperparameters),
        }
        job = self.store.create_training_job(
            dataset_id=dataset["id"],
            harness=request.harness,
            backend=request.backend,
            algorithm=request.algorithm,
            manifest=manifest,
        )
        backend = self.backends[request.backend]
        try:
            response = backend.submit(
                job_id=job["id"],
                dataset_path=Path(dataset["path"]),
                manifest=manifest,
            )
        except RemoteBackendError as error:
            self.store.update_training_job(
                job["id"], status="failed", error=str(error)
            )
            raise AgentRLControlError(str(error), 502) from error
        external_id = str(response.get("id") or response.get("job_id") or job["id"])
        return self.store.update_training_job(
            job["id"],
            status=_worker_status(response.get("status"), "queued"),
            external_id=external_id,
            metrics=response.get("metrics") if isinstance(response.get("metrics"), dict) else None,
            artifacts=response.get("artifacts")
            if isinstance(response.get("artifacts"), list)
            else None,
        )

    def refresh_job(self, job_id: str) -> dict[str, Any]:
        job = self.store.get_training_job(job_id)
        if job is None:
            raise AgentRLControlError("training job not found", 404)
        if job["status"] in {"completed", "failed", "cancelled"}:
            return job
        if not job.get("external_id"):
            return job
        backend = self.backends[job["backend"]]
        try:
            response = backend.status(str(job["external_id"]))
        except RemoteBackendError as error:
            return self.store.update_training_job(
                job_id, status="failed", error=str(error)
            ) or job
        status = response.get("status", job["status"])
        if status not in {"queued", "running", "completed", "failed", "cancelled"}:
            status = job["status"]
        return self.store.update_training_job(
            job_id,
            status=status,
            metrics=response.get("metrics")
            if isinstance(response.get("metrics"), dict)
            else job["metrics"],
            artifacts=response.get("artifacts")
            if isinstance(response.get("artifacts"), list)
            else job["artifacts"],
            error=str(response["error"]) if response.get("error") else None,
        ) or job

    def list_training_jobs(self) -> list[dict[str, Any]]:
        jobs = self.store.list_training_jobs()
        return [
            self.refresh_job(job["id"])
            if job["status"] in {"queued", "running"} and job.get("external_id")
            else job
            for job in jobs
        ]

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        job = self.store.get_training_job(job_id)
        if job is None:
            raise AgentRLControlError("training job not found", 404)
        if job["status"] in {"completed", "failed", "cancelled"}:
            return job
        if job.get("external_id"):
            try:
                self.backends[job["backend"]].cancel(str(job["external_id"]))
            except RemoteBackendError as error:
                raise AgentRLControlError(str(error), 502) from error
        return self.store.update_training_job(job_id, status="cancelled") or job

    def create_evaluation(self, request: EvaluationJobRequest) -> dict[str, Any]:
        if not self.evaluator.capability.available:
            raise AgentRLControlError(
                "evaluation worker is unavailable: "
                f"{self.evaluator.capability.reason}",
                409,
            )
        training_job = self.store.get_training_job(request.training_job_id)
        if training_job is None:
            raise AgentRLControlError("training job not found", 404)
        if training_job["status"] != "completed":
            raise AgentRLControlError(
                "training job must complete before evaluation", 409
            )
        artifacts = (
            training_job["artifacts"]
            if isinstance(training_job["artifacts"], list)
            else []
        )
        if not artifacts and not request.candidate_model:
            raise AgentRLControlError(
                "training job has no artifact and candidate_model is empty", 409
            )
        dataset = self.store.get_dataset(training_job["dataset_id"])
        if dataset is None:
            raise AgentRLControlError("dataset not found", 404)
        manifest = {
            "schema": "opentalos-agentrl-eval-v1",
            "harness": training_job["harness"],
            "training_job_id": training_job["id"],
            "baseline_model": request.baseline_model,
            "candidate_model": request.candidate_model,
            "artifacts": artifacts,
            "hyperparameters": redact_value(request.hyperparameters),
        }
        evaluation = self.store.create_evaluation(
            training_job_id=training_job["id"],
            dataset_id=dataset["id"],
            harness=training_job["harness"],
            name=request.name,
            baseline_model=request.baseline_model,
            candidate_model=request.candidate_model,
            manifest=manifest,
        )
        try:
            response = self.evaluator.submit(
                evaluation_id=evaluation["id"],
                dataset_path=Path(dataset["path"]),
                dataset_digest=dataset["digest"],
                manifest=manifest,
            )
        except RemoteEvaluationError as error:
            self.store.update_evaluation(
                evaluation["id"], status="failed", error=str(error)
            )
            raise AgentRLControlError(str(error), 502) from error
        external_id = str(
            response.get("id") or response.get("evaluation_id") or evaluation["id"]
        )
        return self.store.update_evaluation(
            evaluation["id"],
            status=_worker_status(response.get("status"), "queued"),
            external_id=external_id,
            metrics=response.get("metrics")
            if isinstance(response.get("metrics"), dict)
            else None,
            cases=response.get("cases")
            if isinstance(response.get("cases"), list)
            else None,
            artifacts=response.get("artifacts")
            if isinstance(response.get("artifacts"), list)
            else None,
        ) or evaluation

    def refresh_evaluation(self, evaluation_id: str) -> dict[str, Any]:
        evaluation = self.store.get_evaluation(evaluation_id)
        if evaluation is None:
            raise AgentRLControlError("evaluation not found", 404)
        if evaluation["status"] in {"completed", "failed", "cancelled"}:
            return evaluation
        if not evaluation.get("external_id"):
            return evaluation
        try:
            response = self.evaluator.status(str(evaluation["external_id"]))
        except RemoteEvaluationError as error:
            return self.store.update_evaluation(
                evaluation_id, status="failed", error=str(error)
            ) or evaluation
        status = response.get("status", evaluation["status"])
        if status not in {"queued", "running", "completed", "failed", "cancelled"}:
            status = evaluation["status"]
        return self.store.update_evaluation(
            evaluation_id,
            status=status,
            metrics=response.get("metrics")
            if isinstance(response.get("metrics"), dict)
            else evaluation["metrics"],
            cases=response.get("cases")
            if isinstance(response.get("cases"), list)
            else evaluation["cases"],
            artifacts=response.get("artifacts")
            if isinstance(response.get("artifacts"), list)
            else evaluation["artifacts"],
            error=str(response["error"]) if response.get("error") else None,
        ) or evaluation

    def list_evaluations(self) -> list[dict[str, Any]]:
        evaluations = self.store.list_evaluations()
        return [
            self.refresh_evaluation(item["id"])
            if item["status"] in {"queued", "running"} and item.get("external_id")
            else item
            for item in evaluations
        ]

    def cancel_evaluation(self, evaluation_id: str) -> dict[str, Any]:
        evaluation = self.store.get_evaluation(evaluation_id)
        if evaluation is None:
            raise AgentRLControlError("evaluation not found", 404)
        if evaluation["status"] in {"completed", "failed", "cancelled"}:
            return evaluation
        if evaluation.get("external_id"):
            try:
                self.evaluator.cancel(str(evaluation["external_id"]))
            except RemoteEvaluationError as error:
                raise AgentRLControlError(str(error), 502) from error
        return self.store.update_evaluation(
            evaluation_id, status="cancelled"
        ) or evaluation

    def release_evaluation(
        self,
        evaluation_id: str,
        request: EvaluationReleaseRequest,
    ) -> dict[str, Any]:
        evaluation = self.store.get_evaluation(evaluation_id)
        if evaluation is None:
            raise AgentRLControlError("evaluation not found", 404)
        if evaluation["status"] != "completed":
            raise AgentRLControlError(
                "only a completed evaluation can change release status", 409
            )
        label = request.label.strip() if request.label else None
        if request.status == "released" and not label:
            raise AgentRLControlError(
                "release label is required when publishing an artifact", 400
            )
        return self.store.update_evaluation_release(
            evaluation_id,
            status=request.status,
            label=label,
        ) or evaluation

    def _harness(self, harness: HarnessId):
        adapter = self.harnesses.get(harness)
        if adapter is None or not adapter.capability.available:
            reason = adapter.capability.reason if adapter else "unknown harness"
            raise AgentRLControlError(f"{harness} is unavailable: {reason}", 409)
        return adapter


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _worker_status(value: Any, fallback: str) -> str:
    status = str(value or fallback)
    return (
        status
        if status in {"queued", "running", "completed", "failed", "cancelled"}
        else fallback
    )


def _atomic_write_lines(path: Path, values: list[dict[str, Any]]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        for value in values:
            handle.write(
                json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n"
            )
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
