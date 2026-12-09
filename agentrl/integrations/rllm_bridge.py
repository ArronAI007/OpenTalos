"""Native rLLM AgentFlow wrapper that reports Episodes to OpenTalos AgentRL."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from domain import RewardSignal, TraceStep
from integrations.common import (
    EpisodeReporter,
    ReporterConfig,
    finite_float,
    json_safe,
    make_episode,
    task_identity,
    token_ids,
)


logger = logging.getLogger(__name__)


class OpenTalosRLLMFlow:
    """Wrap an rLLM AgentFlow without changing its rollout behavior."""

    def __init__(
        self,
        delegate: Any,
        *,
        reporter: EpisodeReporter | None = None,
    ) -> None:
        self.delegate = delegate
        self.reporter = reporter or EpisodeReporter(ReporterConfig.from_env())

    @property
    def name(self) -> str:
        return str(getattr(self.delegate, "name", "default_traj_name"))

    @property
    def needs_env(self) -> bool:
        return bool(getattr(self.delegate, "needs_env", False))

    @property
    def install_script(self) -> str | None:
        return getattr(self.delegate, "install_script", None)

    def run(self, task: Any, config: Any, **kwargs: Any) -> Any:
        runner = getattr(self.delegate, "run", None)
        if runner is None:
            raise TypeError("delegated rLLM AgentFlow has no run method")
        result = runner(task, config, **kwargs)
        self._report(result, task, config)
        return result

    async def arun(self, task: Any, config: Any, **kwargs: Any) -> Any:
        try:
            from rllm.types import run_agent_flow
        except ImportError as error:
            raise RuntimeError(
                "the rLLM SDK must be installed to use OpenTalosRLLMFlow"
            ) from error
        result = await run_agent_flow(
            self.delegate,
            task,
            config,
            env=kwargs.get("env"),
        )
        await asyncio.to_thread(self._report, result, task, config)
        return result

    def _report(self, result: Any, task: Any, config: Any) -> None:
        episodes = episode_to_open_talos(
            result,
            task=task,
            model_id=getattr(config, "model", None),
            agent_id=self.reporter.config.agent_id,
        )
        if episodes:
            outcome = self.reporter.report(episodes)
            if outcome.get("error"):
                logger.warning(
                    "AgentRL episode report failed: %s", outcome["error"]
                )


def episode_to_open_talos(
    episode: Any,
    *,
    task: Any,
    model_id: str | None,
    agent_id: str | None,
) -> list[Any]:
    trajectories = getattr(episode, "trajectories", None)
    if isinstance(episode, list):
        trajectories = episode
    if not isinstance(trajectories, list):
        return []
    task_value = getattr(episode, "task", task)
    task_base = task_identity(task_value, task_identity(task, "task"))
    episode_id = str(getattr(episode, "id", task_base))
    metrics = getattr(episode, "metrics", None)
    metrics = metrics if isinstance(metrics, dict) else {}
    output = []
    for trajectory_index, trajectory in enumerate(trajectories):
        steps: list[TraceStep] = []
        for step_index, step in enumerate(
            getattr(trajectory, "steps", []) or []
        ):
            prompt = token_ids(getattr(step, "prompt_ids", []))
            completion = token_ids(getattr(step, "response_ids", []))
            if not prompt or not completion:
                continue
            logprobs = [
                value
                for item in (getattr(step, "logprobs", []) or [])
                if (value := finite_float(item)) is not None
            ]
            if logprobs and len(logprobs) != len(completion):
                logprobs = []
            action = getattr(step, "action", None)
            steps.append(
                TraceStep(
                    index=len(steps),
                    prompt_token_ids=prompt,
                    completion_token_ids=completion,
                    logprobs=logprobs,
                    tool_name=_tool_name(action),
                    tool_arguments=_tool_arguments(action),
                    observation=_text(getattr(step, "observation", None)),
                    metadata={
                        "native_harness": "rllm",
                        "native_step_id": str(getattr(step, "id", step_index)),
                        "native_trajectory_uid": str(
                            getattr(trajectory, "uid", trajectory_index)
                        ),
                        "weight_version": getattr(step, "weight_version", None),
                        "metadata": json_safe(getattr(step, "metadata", None)),
                    },
                )
            )
        if not steps:
            continue
        reward = finite_float(getattr(trajectory, "reward", None))
        if reward is None:
            reward = finite_float(metrics.get("reward"))
        if reward is None:
            reward = 0.0
        reward_signals = [RewardSignal(name="outcome", value=reward)]
        signals = getattr(trajectory, "signals", None)
        if isinstance(signals, dict):
            for name, value in signals.items():
                finite = finite_float(value)
                if finite is not None:
                    reward_signals.append(
                        RewardSignal(name=str(name), value=finite, source="signal")
                    )
        termination = getattr(episode, "termination_reason", None)
        termination_value = getattr(termination, "value", termination)
        status = (
            "completed"
            if termination_value in {None, "completed", "finished", "truncated"}
            else "failed"
        )
        output.append(
            make_episode(
                task_id=task_base,
                agent_id=agent_id,
                model_id=model_id,
                status=status,
                steps=steps,
                rewards=reward_signals,
                final_reward=reward,
                metadata={
                    "native_harness": "rllm",
                    "native_episode_id": episode_id,
                    "native_trajectory_name": str(
                        getattr(trajectory, "name", "default_traj_name")
                    ),
                    "termination_reason": json_safe(termination_value),
                    "task": json_safe(task_value),
                    "episode_metadata": json_safe(
                        getattr(episode, "metadata", None)
                    ),
                },
            )
        )
    return output


def _tool_name(action: Any) -> str | None:
    if isinstance(action, dict):
        name = action.get("name") or action.get("tool")
        return str(name) if name else None
    name = getattr(action, "name", None)
    return str(name) if name else None


def _tool_arguments(action: Any) -> str | None:
    if isinstance(action, dict):
        value = action.get("arguments", action.get("args"))
    else:
        value = getattr(action, "arguments", None)
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(json_safe(value), ensure_ascii=False, sort_keys=True)


def _text(value: Any) -> str | None:
    if value is None:
        return None
    return value if isinstance(value, str) else json.dumps(
        json_safe(value), ensure_ascii=False, sort_keys=True
    )
