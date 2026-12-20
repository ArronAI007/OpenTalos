"""AgentRL control-plane orchestration independent of GPU frameworks."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any

from adapters.agent_lightning import AgentLightningAdapter, RLLMHarnessAdapter
from adapters.local_agents import ExternalAgentHarnessAdapter, OpenTalosHarnessAdapter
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
    RegressionGate,
    TrainingJobRequest,
)
from registry import (
    ModelArtifactRegistry,
    RegistryConflict,
    RegistryError,
    build_artifact_registry,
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
        registry: ModelArtifactRegistry | None = None,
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
        self.capture_sources = {
            "opentalos": OpenTalosHarnessAdapter(),
            "external": ExternalAgentHarnessAdapter(),
        }
        self.backends = backends or {
            "verl": RemoteTrainingBackend("verl"),
            "areal": RemoteTrainingBackend("areal"),
        }
        self.evaluator = evaluator or RemoteEvaluationWorker()
        self.registry = registry or build_artifact_registry(self.data_dir)

    def capabilities(self) -> CapabilitiesResponse:
        harnesses = [adapter.capability for adapter in self.harnesses.values()]
        capture_sources = [
            adapter.capability for adapter in self.capture_sources.values()
        ]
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
            capture_sources=capture_sources,
            backends=backends,
            supported_pairs=supported_pairs,
            evaluation_worker=self.evaluator.capability,
            model_registry=self.registry.capability,
        )

    def list_capture_traces(
        self,
        source: str,
        *,
        limit: int = 100,
        agent: str | None = None,
    ) -> list[dict[str, Any]]:
        if source not in {"opentalos", "external"}:
            raise AgentRLControlError("unknown capture source", 404)
        from local_capture import list_local_traces

        return list_local_traces(source, limit=limit, agent=agent)

    def _import_local_capture(
        self,
        capture_id: str,
        harness: str,
        trace_ids: list[str] | None = None,
    ) -> None:
        if harness not in {"opentalos", "external"}:
            return
        import threading

        def worker() -> None:
            try:
                from local_capture import import_local_episodes

                episodes = import_local_episodes(
                    harness,
                    limit=5 if harness == "opentalos" else 3,
                    trace_ids=trace_ids,
                )
            except Exception as error:  # noqa: BLE001
                self.store.fail_capture_run(
                    capture_id, f"本地轨迹读取失败：{error}"
                )
                return
            if not episodes:
                self.store.fail_capture_run(
                    capture_id, "没有找到可导入的轨迹（所选会话为空或无法读取）"
                )
                return
            try:
                self.ingest_episodes(capture_id, episodes)
                self.store.complete_capture_run(capture_id)
            except Exception as error:  # noqa: BLE001
                self.store.fail_capture_run(capture_id, f"轨迹导入失败：{error}")

        threading.Thread(
            target=worker,
            daemon=True,
            name=f"agentrl-local-capture-{capture_id[:8]}",
        ).start()

    def create_capture_run(self, request: CaptureRunRequest) -> dict[str, Any]:
        adapter = self._capture_adapter(request.harness)
        config = redact_value(request.model_dump(mode="json"))
        # Idempotent creation: clicking create twice with the same harness, name
        # and config reuses the existing capture record instead of duplicating it.
        for existing in self.store.list_capture_runs():
            if (
                existing.get("harness") == request.harness
                and existing.get("name") == request.name
                and existing.get("config") == config
            ):
                manifest = adapter.capture_manifest(
                    capture_run_id=str(existing["id"]),
                    control_plane_url=self.control_plane_url,
                    request=config,
                )
                updated = self.store.update_capture_manifest(
                    str(existing["id"]), manifest
                )
                if int(existing.get("episode_count") or 0) == 0:
                    self._import_local_capture(
                        str(existing["id"]), request.harness, request.trace_ids
                    )
                    updated = self.store.get_capture_run(str(existing["id"])) or updated
                return updated or existing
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
        self._import_local_capture(capture_id, request.harness, request.trace_ids)
        if request.harness in {"opentalos", "external"}:
            run = self.store.get_capture_run(capture_id) or run
        return run

    def delete_capture_run(self, run_id: str) -> bool:
        return self.store.delete_capture_run(run_id)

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
            source_harness = capture["harness"]
            harness = (
                source_harness
                if source_harness in {"agent_lightning", "rllm"}
                else "agent_lightning"
            )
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
                "source_capture_harness": capture["harness"] if request.capture_run_id else None,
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
            "auto_regression": (
                redact_value(request.auto_regression.model_dump(mode="json"))
                if request.auto_regression
                else None
            ),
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
            return self._maybe_start_auto_regression(job)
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
        updated = self.store.update_training_job(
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
        return self._maybe_start_auto_regression(updated)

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
            "gate": request.gate.model_dump(mode="json"),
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
        updated = self.store.update_evaluation(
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
        return self._apply_regression_gate(updated)

    def refresh_evaluation(self, evaluation_id: str) -> dict[str, Any]:
        evaluation = self.store.get_evaluation(evaluation_id)
        if evaluation is None:
            raise AgentRLControlError("evaluation not found", 404)
        if evaluation["status"] in {"completed", "failed", "cancelled"}:
            return self._apply_regression_gate(evaluation)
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
        updated = self.store.update_evaluation(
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
        return self._apply_regression_gate(updated)

    def list_evaluations(self) -> list[dict[str, Any]]:
        evaluations = self.store.list_evaluations()
        return [
            self.refresh_evaluation(item["id"])
            if item["status"] in {"queued", "running"} and item.get("external_id")
            else (
                self._apply_regression_gate(item)
                if item["status"] == "completed"
                else item
            )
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
        evaluation = self.refresh_evaluation(evaluation_id)
        if evaluation is None:
            raise AgentRLControlError("evaluation not found", 404)
        if evaluation["status"] != "completed":
            raise AgentRLControlError(
                "only a completed evaluation can change release status", 409
            )
        label = request.label.strip() if request.label else None
        if request.status in {"approved", "released"}:
            gate = evaluation.get("gates") or {}
            if gate.get("passed") is not True:
                raise AgentRLControlError(
                    "regression gate has not passed: "
                    + "; ".join(gate.get("reasons") or ["unknown gate failure"]),
                    409,
                )
        if request.status == "released" and not label:
            raise AgentRLControlError(
                "release label is required when publishing an artifact", 400
            )
        if request.status != "released":
            return self.store.update_evaluation_release(
                evaluation_id,
                status=request.status,
                label=label,
            ) or evaluation

        existing = self.store.get_model_release(label or "")
        if existing is not None:
            if existing["evaluation_id"] != evaluation_id:
                raise AgentRLControlError(
                    f"release label already belongs to evaluation "
                    f"{existing['evaluation_id']}",
                    409,
                )
            updated = self.store.update_evaluation_release(
                evaluation_id,
                status="released",
                label=label,
            ) or evaluation
            return {**updated, "model_release": existing}

        training_job = self.store.get_training_job(evaluation["training_job_id"])
        if training_job is None:
            raise AgentRLControlError("training job not found", 404)
        artifact = _publishable_artifact(training_job.get("artifacts"))
        try:
            published = self.registry.publish(
                evaluation_id=evaluation_id,
                label=label or "",
                channel=request.channel,
                artifact=artifact,
                metadata={
                    "training_job_id": evaluation["training_job_id"],
                    "dataset_id": evaluation["dataset_id"],
                    "harness": evaluation["harness"],
                    "baseline_model": evaluation["baseline_model"],
                    "candidate_model": evaluation["candidate_model"],
                    "metrics": evaluation["metrics"],
                    "gate": evaluation["gates"],
                },
            )
        except RegistryConflict as error:
            raise AgentRLControlError(str(error), 409) from error
        except RegistryError as error:
            raise AgentRLControlError(str(error), 409) from error

        release = self.store.create_model_release(
            evaluation_id=evaluation_id,
            label=label or "",
            registry=str(published.get("registry") or "unknown"),
            revision=str(published.get("revision") or ""),
            digest=str(
                published.get("digest")
                or (published.get("manifest") or {}).get("artifact", {}).get("sha256")
                or ""
            ),
            artifact_name=str(artifact.get("name") or "artifact"),
            channel=request.channel,
            manifest=published,
        )
        updated = self.store.update_evaluation_release(
            evaluation_id,
            status="released",
            label=label,
        ) or evaluation
        return {**updated, "model_release": release}

    def list_model_releases(self) -> list[dict[str, Any]]:
        return self.store.list_model_releases()

    def activate_model_release(
        self, label: str, channel: str
    ) -> dict[str, Any]:
        existing = self.store.get_model_release(label)
        if existing is None:
            raise AgentRLControlError("model release not found", 404)
        try:
            pointer = self.registry.activate(label, channel)
        except RegistryError as error:
            raise AgentRLControlError(str(error), 409) from error
        released = self.store.activate_model_release(label, channel)
        if released is None:
            raise AgentRLControlError("model release activation failed", 500)
        return {**released, "channel_pointer": pointer}

    def verify_model_release(self, label: str) -> dict[str, Any]:
        existing = self.store.get_model_release(label)
        if existing is None:
            raise AgentRLControlError("model release not found", 404)
        try:
            manifest = self.registry.verify(label)
        except RegistryError as error:
            raise AgentRLControlError(str(error), 409) from error
        return {
            "label": label,
            "verified": True,
            "digest": manifest.get("artifact", {}).get("sha256"),
            "manifest": manifest,
        }

    def _apply_regression_gate(
        self, evaluation: dict[str, Any]
    ) -> dict[str, Any]:
        if evaluation.get("status") != "completed":
            return evaluation
        raw_gate = evaluation.get("manifest", {}).get("gate") or {}
        gate = RegressionGate.model_validate(raw_gate)
        result = _regression_gate_result(
            metrics=evaluation.get("metrics") or {},
            cases=evaluation.get("cases") or [],
            gate=gate,
        )
        return self.store.update_evaluation(
            evaluation["id"], gates=result
        ) or evaluation

    def _maybe_start_auto_regression(
        self, job: dict[str, Any]
    ) -> dict[str, Any]:
        if job.get("status") != "completed":
            return job
        config = job.get("manifest", {}).get("auto_regression")
        if not isinstance(config, dict):
            return job
        if self.store.list_evaluations_for_training_job(job["id"]):
            return job
        request = EvaluationJobRequest(
            name=f"auto-regression-{job['id'][:8]}",
            training_job_id=job["id"],
            baseline_model=str(config["baseline_model"]),
            candidate_model=config.get("candidate_model"),
            hyperparameters=config.get("hyperparameters") or {},
            gate=RegressionGate.model_validate(config.get("gate") or {}),
        )
        try:
            self.create_evaluation(request)
        except AgentRLControlError as error:
            if self.store.list_evaluations_for_training_job(job["id"]):
                return self.store.get_training_job(job["id"]) or job
            dataset_id = job["dataset_id"]
            manifest = {
                "schema": "opentalos-agentrl-eval-v1",
                "harness": job["harness"],
                "training_job_id": job["id"],
                "baseline_model": request.baseline_model,
                "candidate_model": request.candidate_model,
                "gate": request.gate.model_dump(mode="json"),
                "auto_regression": True,
            }
            evaluation = self.store.create_evaluation(
                training_job_id=job["id"],
                dataset_id=dataset_id,
                harness=job["harness"],
                name=request.name,
                baseline_model=request.baseline_model,
                candidate_model=request.candidate_model,
                manifest=manifest,
            )
            self.store.update_evaluation(
                evaluation["id"],
                status="failed",
                error=f"automatic regression failed: {error}",
            )
        return self.store.get_training_job(job["id"]) or job

    def _capture_adapter(self, harness: HarnessId):
        adapter = self.capture_sources.get(harness) or self.harnesses.get(harness)
        if adapter is None or not adapter.capability.available:
            reason = adapter.capability.reason if adapter else "unknown harness"
            raise AgentRLControlError(f"{harness} is unavailable: {reason}", 409)
        return adapter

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


def _publishable_artifact(artifacts: Any) -> dict[str, Any]:
    if not isinstance(artifacts, list):
        raise AgentRLControlError("training job has no artifact inventory", 409)
    rejected_simulated = False
    for item in artifacts:
        if not isinstance(item, dict):
            continue
        if item.get("simulated") is True:
            rejected_simulated = True
            continue
        path = str(item.get("path") or "").strip()
        digest = str(item.get("sha256") or "").strip()
        if path and (len(digest) == 64 or Path(path).is_dir()):
            return item
    reason = (
        "simulated training artifacts cannot be published"
        if rejected_simulated
        else "training job has no immutable artifact with path and sha256"
    )
    raise AgentRLControlError(reason, 409)


def _regression_gate_result(
    *,
    metrics: dict[str, Any],
    cases: list[Any],
    gate: RegressionGate,
) -> dict[str, Any]:
    numeric_cases = [item for item in cases if isinstance(item, dict)]

    def metric(name: str) -> float | None:
        return _finite_number(metrics.get(name))

    baseline = metric("baseline_reward")
    candidate = metric("candidate_reward")
    if baseline is None and numeric_cases:
        values = [
            value
            for item in numeric_cases
            if (value := _finite_number(item.get("baseline_reward"))) is not None
        ]
        baseline = sum(values) / len(values) if values else None
    if candidate is None and numeric_cases:
        values = [
            value
            for item in numeric_cases
            if (value := _finite_number(item.get("candidate_reward"))) is not None
        ]
        candidate = sum(values) / len(values) if values else None
    delta = metric("delta")
    if delta is None and baseline is not None and candidate is not None:
        delta = candidate - baseline
    pass_rate = metric("pass_rate")
    regressions = sum(
        1
        for item in numeric_cases
        if (base := _finite_number(item.get("baseline_reward"))) is not None
        and (cand := _finite_number(item.get("candidate_reward"))) is not None
        and cand + 1e-12 < base
    )
    if pass_rate is None and numeric_cases:
        comparable = [
            (base, cand)
            for item in numeric_cases
            if (base := _finite_number(item.get("baseline_reward"))) is not None
            and (cand := _finite_number(item.get("candidate_reward"))) is not None
        ]
        pass_rate = (
            sum(candidate > baseline for baseline, candidate in comparable)
            / len(comparable)
            if comparable
            else None
        )
    reasons: list[str] = []
    if len(numeric_cases) < gate.minimum_cases:
        reasons.append(
            f"case count {len(numeric_cases)} is below {gate.minimum_cases}"
        )
    if delta is None:
        reasons.append("candidate delta is unavailable")
    elif delta + 1e-12 < gate.minimum_delta:
        reasons.append(
            f"delta {delta:.6f} is below {gate.minimum_delta:.6f}"
        )
    if pass_rate is None:
        reasons.append("pass rate is unavailable")
    elif not 0.0 <= pass_rate <= 1.0:
        reasons.append("pass rate must be between 0 and 1")
    elif pass_rate + 1e-12 < gate.minimum_pass_rate:
        reasons.append(
            f"pass rate {pass_rate:.6f} is below {gate.minimum_pass_rate:.6f}"
        )
    if regressions > gate.maximum_regressions:
        reasons.append(
            f"{regressions} regressions exceed {gate.maximum_regressions}"
        )
    if metrics.get("simulated") is True and not gate.allow_simulated:
        reasons.append("simulated evaluation results cannot satisfy a release gate")
    return {
        "passed": not reasons,
        "reasons": reasons,
        "baseline_reward": baseline,
        "candidate_reward": candidate,
        "delta": delta,
        "pass_rate": pass_rate,
        "regressions": regressions,
        "case_count": len(numeric_cases),
        "config": gate.model_dump(mode="json"),
    }


def _finite_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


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
