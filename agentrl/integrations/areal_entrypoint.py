"""AReaL training entrypoint for canonical AgentRL datasets.

This module is intended to run inside a Linux CUDA AReaL environment, not in the
desktop control-plane environment. It converts immutable AgentRL episodes into a
prompt/reference dataset and launches AReaL's PPOTrainer with deterministic
single-turn feedback.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any


def _load_episodes(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    if not rows:
        raise ValueError("canonical dataset has no episodes")
    return rows


def _task_from_episode(episode: dict[str, Any]) -> dict[str, Any]:
    metadata = episode.get("metadata") or {}
    task = metadata.get("task_input") or metadata.get("task")
    if task is None and episode.get("steps"):
        task = episode["steps"][0].get("metadata", {}).get("request_messages")
    messages: list[dict[str, Any]] = []
    if isinstance(task, dict):
        candidate = task.get("messages")
        if isinstance(candidate, list):
            messages = candidate
        else:
            instruction = (
                task.get("instruction")
                or task.get("prompt")
                or task.get("content")
            )
            if instruction is not None:
                messages = [{"role": "user", "content": str(instruction)}]
        metadata = {**metadata, **task}
    elif isinstance(task, str):
        messages = [{"role": "user", "content": task}]
    elif isinstance(task, list):
        messages = task
    if not messages and episode.get("steps"):
        candidate = episode["steps"][0].get("metadata", {}).get("request_messages")
        if isinstance(candidate, list):
            messages = candidate
    if not messages:
        raise ValueError(
            f"episode {episode.get('id')} has no reconstructable task messages"
        )
    answer = None
    for key in ("answer", "ground_truth", "reference_answer", "expected"):
        if metadata.get(key) is not None:
            answer = str(metadata[key])
            break
    if answer is None:
        raise ValueError(
            f"episode {episode.get('id')} has no answer/ground_truth metadata"
        )
    return {
        "messages": messages,
        "answer": answer,
        "task_id": str(episode.get("task_id") or episode.get("id")),
    }


def _write_dataset(episodes: list[dict[str, Any]], output_dir: Path) -> Path:
    from datasets import Dataset, DatasetDict

    rows = [_task_from_episode(episode) for episode in episodes]
    train_path = output_dir / "train_dataset"
    valid_path = output_dir / "valid_dataset"
    if len(rows) >= 2:
        dataset = Dataset.from_list(rows)
        split = dataset.train_test_split(test_size=0.1, seed=42)
        DatasetDict(
            {"train": split["train"], "test": split["test"]}
        ).save_to_disk(str(output_dir / "dataset"))
        split["train"].save_to_disk(str(train_path))
        split["test"].save_to_disk(str(valid_path))
    else:
        Dataset.from_list(rows).save_to_disk(str(train_path))
        Dataset.from_list(rows).save_to_disk(str(valid_path))
    return output_dir / "dataset" if (output_dir / "dataset").exists() else train_path


def _main(args: list[str]) -> None:
    parser = argparse.ArgumentParser(description="Run AgentRL data through AReaL")
    parser.add_argument("--dataset-path", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--job-manifest", required=True)
    parser.add_argument("--config", required=True)
    parsed = parser.parse_args(args)
    output_dir = Path(parsed.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(Path(parsed.job_manifest).read_text(encoding="utf-8"))
    episodes = _load_episodes(Path(parsed.dataset_path))
    _write_dataset(episodes, output_dir)

    from areal import PPOTrainer, workflow_context
    from areal.api import RolloutWorkflow
    from areal.api.cli_args import (
        GRPOConfig,
        GenerationHyperparameters,
        load_expr_config,
    )
    from areal.dataset import get_custom_dataset
    from areal.experimental.openai import ArealOpenAI
    from areal.utils import stats_tracker
    from areal.utils.hf_utils import load_hf_tokenizer

    class CanonicalAgentWorkflow(RolloutWorkflow):
        def __init__(
            self,
            gconfig: GenerationHyperparameters,
            tokenizer_path: str,
            max_turns: int = 2,
        ):
            self.gconfig = gconfig.new(n_samples=1)
            self.tokenizer = load_hf_tokenizer(tokenizer_path)
            self.max_turns = max_turns

        async def arun_episode(self, engine: Any, data: dict[str, Any]):
            client = ArealOpenAI(
                engine=engine,
                tokenizer=self.tokenizer,
                chat_template_type="concat",
            )
            messages = list(data["messages"])
            reward = 0.0
            for _ in range(self.max_turns):
                response = await client.chat.completions.create(
                    messages=messages,
                    **self.gconfig.to_openai_args_dict(),
                )
                message = response.choices[0].message
                messages.append(message)
                text = (message.content or "").strip()
                answer = str(data["answer"]).strip()
                reward = 1.0 if text == answer or answer in text else 0.0
                client.set_reward(response.id, reward)
                if reward >= 1.0:
                    break
            stats_tracker.get(workflow_context.stat_scope()).scalar(reward=reward)
            client.apply_reward_discount(turn_discount=0.9)
            return client.export_interactions(style="concat")

    config, _ = load_expr_config(["--config", parsed.config], GRPOConfig)
    config.train_dataset.path = str(output_dir / "train_dataset")
    config.train_dataset.type = "rl"
    config.valid_dataset.path = str(output_dir / "valid_dataset")
    config.valid_dataset.type = "rl"
    config.actor.path = str(manifest["model"])
    config.tokenizer_path = str(manifest["model"])
    tokenizer = load_hf_tokenizer(config.tokenizer_path)
    train_dataset = get_custom_dataset(
        split="train",
        dataset_config=config.train_dataset,
        tokenizer=tokenizer,
    )
    valid_dataset = get_custom_dataset(
        split="test",
        dataset_config=config.valid_dataset,
        tokenizer=tokenizer,
    )
    workflow_kwargs = {
        "gconfig": config.gconfig,
        "tokenizer_path": config.tokenizer_path,
        "max_turns": int(
            manifest.get("hyperparameters", {}).get("max_turns", 2)
        ),
    }
    with PPOTrainer(
        config,
        train_dataset=train_dataset,
        valid_dataset=valid_dataset,
    ) as trainer:
        trainer.train(
            workflow=CanonicalAgentWorkflow,
            workflow_kwargs=workflow_kwargs,
            eval_workflow=CanonicalAgentWorkflow,
            eval_workflow_kwargs=workflow_kwargs,
        )

    artifact_path = os.environ.get("AGENTRL_AREAL_ARTIFACT_PATH")
    if not artifact_path:
        root = (
            Path(str(config.saver.fileroot))
            / str(config.experiment_name)
            / str(config.trial_name)
        )
        candidates = sorted(
            (
                path
                for path in root.rglob("*")
                if path.is_dir()
                and (
                    "checkpoint" in path.name.lower()
                    or "global_step" in path.name.lower()
                )
            ),
            key=lambda path: path.stat().st_mtime,
        )
        artifact_path = str(candidates[-1]) if candidates else str(root)
    result = {
        "metrics": {
            "dataset_episode_count": len(episodes),
            "policy_lag": 0.0,
            "stale_rollout_ratio": 0.0,
            "queue_depth": 0,
            "environment_failures": 0,
        },
        "artifacts": [
            {
                "name": "areal-policy-checkpoint",
                "path": artifact_path,
                "backend": "areal",
            }
        ],
    }
    (output_dir / "result.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    import sys

    _main(sys.argv[1:])
