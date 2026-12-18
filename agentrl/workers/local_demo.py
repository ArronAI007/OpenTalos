"""Bundled CPU local-demo train/eval commands for the desktop AgentRL flow.

The packaged desktop app has no CUDA/verl/AReaL runtime. These commands run
deterministically on the canonical episode dataset so the full control-plane
workflow (dataset -> training job -> regression evaluation -> signed local
model registry release) can be exercised offline. They are clearly marked
``local_demo`` in metrics/artifacts (not presented as GPU policy weights) and
do not claim training with verl/AReaL; set AGENTRL_VERL_COMMAND /
AGENTRL_EVAL_COMMAND or point the worker URLs at real Linux/CUDA workers for
actual training.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_episodes(path: Path) -> list[dict[str, Any]]:
    episodes: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, raw in enumerate(handle, start=1):
            if not raw.strip():
                continue
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as error:
                raise SystemExit(f"dataset line {line_number} is not JSON: {error}")
            if not isinstance(payload, dict):
                raise SystemExit(f"dataset line {line_number} is not an object")
            episodes.append(payload)
    if not episodes:
        raise SystemExit("dataset has no episodes")
    return episodes


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def train(args: argparse.Namespace) -> int:
    dataset_path = Path(args.dataset_path)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(Path(args.job_manifest).read_text(encoding="utf-8"))
    episodes = _read_episodes(dataset_path)
    rewards = [float(item.get("final_reward") or 0.0) for item in episodes]
    mean_reward = sum(rewards) / len(rewards)
    token_steps = sum(
        len(item.get("steps") or [])
        for item in episodes
        if isinstance(item.get("steps"), list)
    )
    artifact_path = output_dir / "local-demo-policy.json"
    _write_json(
        artifact_path,
        {
            "schema": "opentalos-agentrl-local-demo-policy-v1",
            "source": "local-demo-cpu",
            "local_demo": True,
            "backend": manifest.get("backend"),
            "harness": manifest.get("harness"),
            "algorithm": manifest.get("algorithm"),
            "model": manifest.get("model"),
            "dataset_sha256": _sha256(dataset_path),
            "dataset_episode_count": len(episodes),
            "dataset_step_count": token_steps,
            "mean_reward": mean_reward,
        },
    )
    artifact_sha = _sha256(artifact_path)
    _write_json(
        output_dir / "result.json",
        {
            "metrics": {
                "local_demo": True,
                "reward": mean_reward,
                "dataset_episode_count": len(episodes),
                "dataset_step_count": token_steps,
                "policy_sha256": artifact_sha,
            },
            "artifacts": [
                {
                    "name": "local-demo-policy",
                    "path": str(artifact_path),
                    "sha256": artifact_sha,
                    "local_demo": True,
                }
            ],
        },
    )
    return 0


def evaluate(args: argparse.Namespace) -> int:
    dataset_path = Path(args.dataset_path)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(Path(args.evaluation_manifest).read_text(encoding="utf-8"))
    episodes = _read_episodes(dataset_path)
    baseline_reward = 0.0
    cases = []
    for episode in episodes:
        reward = float(episode.get("final_reward") or 0.0)
        cases.append(
            {
                "task_id": str(episode.get("task_id") or "unknown"),
                "episode_id": str(episode.get("id") or ""),
                "baseline_reward": baseline_reward,
                "candidate_reward": reward,
            }
        )
    candidate_reward = (
        sum(case["candidate_reward"] for case in cases) / len(cases)
        if cases
        else 0.0
    )
    delta = candidate_reward - baseline_reward
    pass_rate = (
        sum(case["candidate_reward"] > case["baseline_reward"] for case in cases)
        / len(cases)
        if cases
        else 0.0
    )
    report_path = output_dir / "local-demo-evaluation.json"
    _write_json(
        report_path,
        {
            "schema": "opentalos-agentrl-local-demo-evaluation-v1",
            "source": "local-demo-cpu",
            "local_demo": True,
            "evaluation_id": manifest.get("evaluation_id"),
            "training_job_id": manifest.get("training_job_id"),
            "baseline_model": manifest.get("baseline_model"),
            "candidate_model": manifest.get("candidate_model"),
            "metrics": {
                "baseline_reward": baseline_reward,
                "candidate_reward": candidate_reward,
                "delta": delta,
                "pass_rate": pass_rate,
                "local_demo": True,
            },
            "cases": cases,
        },
    )
    report_sha = _sha256(report_path)
    _write_json(
        output_dir / "result.json",
        {
            "metrics": {
                "local_demo": True,
                "baseline_reward": baseline_reward,
                "candidate_reward": candidate_reward,
                "delta": delta,
                "pass_rate": pass_rate,
            },
            "cases": cases,
            "artifacts": [
                {
                    "name": "local-demo-evaluation",
                    "path": str(report_path),
                    "sha256": report_sha,
                    "local_demo": True,
                }
            ],
        },
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="OpenTalos AgentRL local demo train/eval worker command"
    )
    parser.add_argument("mode", choices=("train", "eval"))
    parser.add_argument("--dataset-path", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--job-manifest")
    parser.add_argument("--evaluation-manifest")
    args = parser.parse_args()
    if args.mode == "train":
        if not args.job_manifest:
            parser.error("--job-manifest is required for train")
        return train(args)
    if not args.evaluation_manifest:
        parser.error("--evaluation-manifest is required for eval")
    return evaluate(args)


if __name__ == "__main__":
    raise SystemExit(main())
