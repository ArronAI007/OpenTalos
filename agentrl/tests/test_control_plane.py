import hashlib
from pathlib import Path

import pytest

from control_plane import AgentRLControlError, AgentRLControlPlane
from control_store import AgentRLControlStore
from domain import (
    AutoRegressionConfig,
    BackendCapability,
    CaptureRunRequest,
    DatasetBuildRequest,
    Episode,
    EvaluationCapability,
    EvaluationJobRequest,
    EvaluationReleaseRequest,
    HarnessCapability,
    RegistryCapability,
    RegressionGate,
    TrainingJobRequest,
    TraceStep,
)
from registry import LocalArtifactRegistry


class FakeHarness:
    capability = HarnessCapability(
        id="agent_lightning",
        name="Agent Lightning",
        available=True,
        capabilities=["transparent_proxy"],
    )

    def capture_manifest(self, *, capture_run_id, control_plane_url, request):
        return {
            "capture_run_id": capture_run_id,
            "endpoint": f"{control_plane_url}/capture-runs/{capture_run_id}/episodes",
        }


class FakeBackend:
    capability = BackendCapability(
        id="verl",
        name="verl",
        available=True,
        capabilities=["grpo"],
    )

    def __init__(self) -> None:
        self.submitted: list[dict] = []
        self.cancelled: list[str] = []
        self.status_value = "running"

    def submit(self, *, job_id, dataset_path, manifest):
        self.submitted.append(
            {
                "job_id": job_id,
                "dataset_path": dataset_path,
                "manifest": manifest,
            }
        )
        return {"id": "worker-job-1", "status": "running"}

    def status(self, external_id):
        return {
            "id": external_id,
            "status": self.status_value,
            "metrics": {"reward": 0.75},
            "artifacts": (
                [
                    {
                        "name": "policy",
                        "path": "/tmp/policy",
                        "sha256": "0" * 64,
                    }
                ]
                if self.status_value == "completed"
                else []
            ),
        }

    def cancel(self, external_id):
        self.cancelled.append(external_id)
        return {"status": "cancelled"}


class FakeEvaluator:
    capability = EvaluationCapability(
        available=True,
        capabilities=["before_after", "same_harness", "pass_rate"],
    )

    def __init__(self) -> None:
        self.status_value = "running"
        self.metrics_override: dict | None = None
        self.cases_override: list[dict] | None = None
        self.submitted: list[dict] = []
        self.cancelled: list[str] = []

    def submit(
        self,
        *,
        evaluation_id,
        dataset_path,
        dataset_digest,
        manifest,
    ):
        self.submitted.append(
            {
                "evaluation_id": evaluation_id,
                "dataset_path": dataset_path,
                "dataset_digest": dataset_digest,
                "manifest": manifest,
            }
        )
        return {"id": "eval-worker-1", "status": "running"}

    def status(self, external_id):
        return {
            "id": external_id,
            "status": self.status_value,
            "metrics": self.metrics_override
            or {
                "baseline_reward": 0.4,
                "candidate_reward": 0.7,
                "delta": 0.3,
                "pass_rate": 0.8,
            },
            "cases": self.cases_override
            or [
                {
                    "task_id": "task-1",
                    "baseline_reward": 0.4,
                    "candidate_reward": 0.7,
                }
            ],
        }

    def cancel(self, external_id):
        self.cancelled.append(external_id)
        return {"status": "cancelled"}


class FakeRegistry:
    capability = RegistryCapability(
        backend="fake",
        available=True,
        capabilities=["immutable", "ed25519", "rollback"],
    )

    def __init__(self) -> None:
        self.published: list[dict] = []
        self.activated: list[tuple[str, str]] = []

    def publish(self, **kwargs):
        self.published.append(kwargs)
        return {
            "registry": "fake",
            "label": kwargs["label"],
            "revision": f"fake:{kwargs['label']}",
            "digest": "a" * 64,
            "manifest": {"artifact": {"sha256": "a" * 64}},
        }

    def activate(self, label, channel):
        self.activated.append((label, channel))
        return {
            "label": label,
            "channel": channel,
            "digest": "a" * 64,
        }

    def verify(self, label):
        return {"label": label}


@pytest.fixture
def control(tmp_path: Path):
    backend = FakeBackend()
    evaluator = FakeEvaluator()
    registry = FakeRegistry()
    plane = AgentRLControlPlane(
        AgentRLControlStore(tmp_path / "control.db"),
        data_dir=tmp_path / "data",
        control_plane_url="http://control.test",
        harnesses={"agent_lightning": FakeHarness()},
        backends={"verl": backend},
        evaluator=evaluator,
        registry=registry,
    )
    return plane, backend, evaluator, registry


def _episode(task_id: str = "task-1") -> Episode:
    return Episode(
        task_id=task_id,
        agent_id="opentalos",
        steps=[
            TraceStep(
                index=0,
                prompt_token_ids=[1, 2, 3],
                completion_token_ids=[4, 5],
                logprobs=[-0.1, -0.2],
                tool_name="read_file",
                observation="api_key=super-secret contents",
            )
        ],
        rewards=[{"name": "outcome", "value": 1.0}],
    )


def test_capture_episode_dataset_and_training_job_flow(control) -> None:
    plane, backend, evaluator, registry = control
    capture = plane.create_capture_run(
        CaptureRunRequest(harness="agent_lightning", name="capture")
    )
    assert capture["manifest"]["endpoint"].endswith(
        f"/capture-runs/{capture['id']}/episodes"
    )

    episode = _episode()
    count = plane.ingest_episodes(capture["id"], [episode])
    assert count == 1
    stored = plane.store.list_episodes(capture_run_id=capture["id"])
    assert "super-secret" not in stored[0]["steps"][0]["observation"]
    assert stored[0]["steps"][0]["observation"].startswith("api_key=***")
    assert plane.ingest_episodes(capture["id"], [episode]) == 1
    completed = plane.complete_capture(capture["id"])
    assert completed["status"] == "completed"

    dataset = plane.build_dataset(
        DatasetBuildRequest(name="agent-data", capture_run_id=capture["id"])
    )
    assert dataset["episode_count"] == 1
    assert Path(dataset["path"]).is_file()

    job = plane.create_training_job(
        TrainingJobRequest(
            dataset_id=dataset["id"],
            harness="agent_lightning",
            backend="verl",
            algorithm="grpo",
            hyperparameters={"api_key": "worker-secret", "max_tokens": 128},
        )
    )
    assert job["status"] == "running"
    assert job["external_id"] == "worker-job-1"
    assert backend.submitted[0]["manifest"]["dataset_digest"] == dataset["digest"]
    assert backend.submitted[0]["manifest"]["hyperparameters"]["api_key"] == "***"
    assert backend.submitted[0]["manifest"]["hyperparameters"]["max_tokens"] == 128

    backend.status_value = "completed"
    refreshed = plane.refresh_job(job["id"])
    assert refreshed["status"] == "completed"
    assert refreshed["metrics"]["reward"] == 0.75

    evaluation = plane.create_evaluation(
        EvaluationJobRequest(
            name="before-after",
            training_job_id=job["id"],
            baseline_model="Qwen/Qwen3-0.6B",
        )
    )
    assert evaluation["status"] == "running"
    assert evaluator.submitted[0]["manifest"]["harness"] == "agent_lightning"
    evaluator.status_value = "completed"
    completed_eval = plane.refresh_evaluation(evaluation["id"])
    assert completed_eval["metrics"]["delta"] == 0.3

    released = plane.release_evaluation(
        evaluation["id"],
        EvaluationReleaseRequest(status="released", label="rl-v1"),
    )
    assert released["release_status"] == "released"
    assert released["release_label"] == "rl-v1"
    assert released["model_release"]["registry"] == "fake"
    assert registry.published[0]["artifact"]["sha256"] == (
        "0" * 64
    )
    releases = plane.list_model_releases()
    assert releases[0]["label"] == "rl-v1"
    activated = plane.activate_model_release("rl-v1", "production")
    assert activated["active"] is True
    assert plane.verify_model_release("rl-v1")["verified"] is True


def test_rejects_missing_token_alignment() -> None:
    with pytest.raises(ValueError, match="logprobs"):
        Episode(
            task_id="bad",
            steps=[
                TraceStep(
                    index=0,
                    prompt_token_ids=[1],
                    completion_token_ids=[2, 3],
                    logprobs=[-0.1],
                )
            ],
            final_reward=0,
        )


def test_unavailable_backend_is_rejected(control) -> None:
    plane, _, _, _ = control
    capture = plane.create_capture_run(
        CaptureRunRequest(harness="agent_lightning", name="capture")
    )
    plane.ingest_episodes(capture["id"], [_episode()])
    dataset = plane.build_dataset(
        DatasetBuildRequest(name="data", capture_run_id=capture["id"])
    )
    with pytest.raises(AgentRLControlError, match="unavailable"):
        plane.create_training_job(
            TrainingJobRequest(
                dataset_id=dataset["id"],
                harness="agent_lightning",
                backend="areal",
            )
        )


def test_auto_regression_gate_blocks_regressions(control) -> None:
    plane, backend, evaluator, _ = control
    capture = plane.create_capture_run(
        CaptureRunRequest(harness="agent_lightning", name="capture")
    )
    plane.ingest_episodes(capture["id"], [_episode("task-gate")])
    dataset = plane.build_dataset(
        DatasetBuildRequest(name="data", capture_run_id=capture["id"])
    )
    job = plane.create_training_job(
        TrainingJobRequest(
            dataset_id=dataset["id"],
            harness="agent_lightning",
            backend="verl",
            auto_regression=AutoRegressionConfig(
                baseline_model="base",
                gate=RegressionGate(maximum_regressions=0),
            ),
        )
    )
    backend.status_value = "completed"
    plane.refresh_job(job["id"])
    evaluations = plane.store.list_evaluations_for_training_job(job["id"])
    assert len(evaluations) == 1
    assert evaluations[0]["name"].startswith("auto-regression")

    evaluator.status_value = "completed"
    evaluator.metrics_override = {
        "baseline_reward": 0.8,
        "candidate_reward": 0.7,
        "delta": -0.1,
        "pass_rate": 0.0,
    }
    evaluator.cases_override = [
        {
            "task_id": "task-gate",
            "baseline_reward": 0.8,
            "candidate_reward": 0.7,
        }
    ]
    failed_gate = plane.refresh_evaluation(evaluations[0]["id"])
    assert failed_gate["gates"]["passed"] is False
    with pytest.raises(AgentRLControlError, match="regression gate"):
        plane.release_evaluation(
            failed_gate["id"],
            EvaluationReleaseRequest(status="approved"),
        )


def test_simulated_evaluation_cannot_pass_default_release_gate(control) -> None:
    plane, backend, evaluator, _ = control
    capture = plane.create_capture_run(
        CaptureRunRequest(harness="agent_lightning", name="capture")
    )
    plane.ingest_episodes(capture["id"], [_episode("task-sim")])
    dataset = plane.build_dataset(
        DatasetBuildRequest(name="data", capture_run_id=capture["id"])
    )
    job = plane.create_training_job(
        TrainingJobRequest(
            dataset_id=dataset["id"],
            harness="agent_lightning",
            backend="verl",
        )
    )
    backend.status_value = "completed"
    plane.refresh_job(job["id"])
    evaluation = plane.create_evaluation(
        EvaluationJobRequest(
            name="simulated",
            training_job_id=job["id"],
            baseline_model="base",
        )
    )
    evaluator.status_value = "completed"
    evaluator.metrics_override = {
        "simulated": True,
        "baseline_reward": 0.2,
        "candidate_reward": 0.8,
        "delta": 0.6,
        "pass_rate": 1.0,
    }
    completed = plane.refresh_evaluation(evaluation["id"])
    assert completed["gates"]["passed"] is False
    assert any("simulated" in reason for reason in completed["gates"]["reasons"])


def test_release_publishes_actual_signed_local_artifact(tmp_path: Path) -> None:
    class FileBackend(FakeBackend):
        def __init__(self, artifact_path: Path) -> None:
            super().__init__()
            self.artifact_path = artifact_path

        def status(self, external_id):
            artifact = self.artifact_path.read_bytes()
            return {
                "id": external_id,
                "status": "completed",
                "metrics": {"reward": 0.8},
                "artifacts": [
                    {
                        "name": "policy",
                        "path": str(self.artifact_path),
                        "sha256": hashlib.sha256(artifact).hexdigest(),
                    }
                ],
            }

    artifact_path = tmp_path / "policy.bin"
    artifact_path.write_bytes(b"real-policy")
    backend = FileBackend(artifact_path)
    evaluator = FakeEvaluator()
    plane = AgentRLControlPlane(
        AgentRLControlStore(tmp_path / "control.db"),
        data_dir=tmp_path / "data",
        control_plane_url="http://control.test",
        harnesses={"agent_lightning": FakeHarness()},
        backends={"verl": backend},
        evaluator=evaluator,
        registry=LocalArtifactRegistry(tmp_path / "registry"),
    )
    capture = plane.create_capture_run(
        CaptureRunRequest(harness="agent_lightning", name="capture")
    )
    plane.ingest_episodes(capture["id"], [_episode("release-task")])
    dataset = plane.build_dataset(
        DatasetBuildRequest(name="data", capture_run_id=capture["id"])
    )
    job = plane.create_training_job(
        TrainingJobRequest(
            dataset_id=dataset["id"],
            harness="agent_lightning",
            backend="verl",
        )
    )
    job = plane.refresh_job(job["id"])
    evaluation = plane.create_evaluation(
        EvaluationJobRequest(
            name="release-eval",
            training_job_id=job["id"],
            baseline_model="base",
        )
    )
    evaluator.status_value = "completed"
    plane.refresh_evaluation(evaluation["id"])
    released = plane.release_evaluation(
        evaluation["id"],
        EvaluationReleaseRequest(status="released", label="signed-v1"),
    )
    assert released["model_release"]["registry"] == "local"
    verified = plane.verify_model_release("signed-v1")
    assert verified["verified"] is True
    assert verified["digest"] == hashlib.sha256(b"real-policy").hexdigest()


def test_create_capture_run_reuses_identical_record(control) -> None:
    plane = control[0]
    request = CaptureRunRequest(harness="agent_lightning", name="same-capture")
    first = plane.create_capture_run(request)
    second = plane.create_capture_run(request)
    assert second["id"] == first["id"]
    assert len(plane.store.list_capture_runs()) == 1
