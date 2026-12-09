from pathlib import Path

import pytest

from control_plane import AgentRLControlError, AgentRLControlPlane
from control_store import AgentRLControlStore
from domain import (
    BackendCapability,
    CaptureRunRequest,
    DatasetBuildRequest,
    Episode,
    EvaluationCapability,
    EvaluationJobRequest,
    EvaluationReleaseRequest,
    HarnessCapability,
    TrainingJobRequest,
    TraceStep,
)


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
            "artifacts": [{"name": "policy", "path": "/tmp/policy"}] if self.status_value == "completed" else [],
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
            "metrics": {
                "baseline_reward": 0.4,
                "candidate_reward": 0.7,
                "delta": 0.3,
                "pass_rate": 0.8,
            },
            "cases": [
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


@pytest.fixture
def control(tmp_path: Path):
    backend = FakeBackend()
    evaluator = FakeEvaluator()
    plane = AgentRLControlPlane(
        AgentRLControlStore(tmp_path / "control.db"),
        data_dir=tmp_path / "data",
        control_plane_url="http://control.test",
        harnesses={"agent_lightning": FakeHarness()},
        backends={"verl": backend},
        evaluator=evaluator,
    )
    return plane, backend, evaluator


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
    plane, backend, evaluator = control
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
    plane, _, _ = control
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
