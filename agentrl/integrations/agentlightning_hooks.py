"""Native Agent Lightning RolloutHooks bridge for OpenTalos AgentRL."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_AGENTRL_ROOT = Path(__file__).resolve().parents[1]
if str(_AGENTRL_ROOT) not in sys.path:
    sys.path.insert(0, str(_AGENTRL_ROOT))

try:
    from agentlightning.hooks import RolloutHooks
    from agentlightning.schemas import Rollout
except ImportError:  # Allows static conversion tests in the lightweight install.
    class RolloutHooks:  # type: ignore[no-redef]
        pass

    Rollout = Any  # type: ignore[misc,assignment]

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


class OpenTalosAgentLightningHooks(RolloutHooks):
    """Convert Agent Lightning model/reward events into canonical AgentRL episodes."""

    def __init__(self, reporter: EpisodeReporter | None = None) -> None:
        self.reporter = reporter or EpisodeReporter(ReporterConfig.from_env())

    def on_succeeded(
        self,
        rollout: Rollout,
        events: dict[str, list[Any]],
        store: Any,
    ) -> None:
        attempt_id = (
            rollout.status.last_attempt_id
            or next(iter(events.keys()), None)
            or "0"
        )
        attempt_events = events.get(attempt_id, [])
        steps: list[TraceStep] = []
        rewards: list[RewardSignal] = []
        errors: list[str] = []
        model_id: str | None = None
        for event_index, event in enumerate(attempt_events):
            event_type = getattr(event, "event_type", None)
            data = getattr(event, "data", None)
            if not isinstance(data, dict):
                continue
            if event_type == "reward":
                value = finite_float(data.get("value"))
                if value is None:
                    errors.append(f"reward event {event_index} has no finite value")
                    continue
                rewards.append(
                    RewardSignal(
                        name=str(data.get("name") or "outcome"),
                        value=value,
                        source=str(data.get("source") or "outcome"),
                    )
                )
                continue
            if event_type != "model_request":
                continue
            try:
                step, event_model = _model_request_step(data, index=len(steps))
            except ValueError as error:
                errors.append(str(error))
                continue
            steps.append(step)
            model_id = event_model or model_id
        if not steps:
            return
        outcome = next(
            (item.value for item in reversed(rewards) if item.name == "outcome"),
            rewards[-1].value if rewards else 0.0,
        )
        episode = make_episode(
            task_id=task_identity(rollout.input, rollout.rollout_id),
            agent_id=self.reporter.config.agent_id,
            model_id=model_id,
            status="completed",
            steps=steps,
            rewards=rewards,
            final_reward=outcome,
            metadata={
                "native_harness": "agent_lightning",
                "rollout_id": rollout.rollout_id,
                "attempt_id": attempt_id,
                "task_input": json_safe(rollout.input),
                "rollout_metadata": json_safe(rollout.metadata),
                "conversion_errors": errors,
            },
        )
        self.reporter.report([episode])


def _model_request_step(
    data: dict[str, Any],
    *,
    index: int,
) -> tuple[TraceStep, str | None]:
    response = data.get("response")
    request = data.get("request")
    if not isinstance(response, dict):
        raise ValueError(f"model_request event {index} has no decoded response")
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError(f"model_request event {index} has no choices")
    choice = choices[0]
    prompt = token_ids(
        response.get("prompt_token_ids")
        or choice.get("prompt_token_ids")
    )
    completion = token_ids(choice.get("token_ids"))
    logprobs: list[float] = []
    raw_logprobs = choice.get("logprobs")
    if isinstance(raw_logprobs, dict):
        content = raw_logprobs.get("content")
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict):
                    value = finite_float(item.get("logprob"))
                    if value is not None:
                        logprobs.append(value)
        elif isinstance(raw_logprobs.get("token_logprobs"), list):
            for item in raw_logprobs["token_logprobs"]:
                value = finite_float(item)
                if value is not None:
                    logprobs.append(value)
    if not prompt or not completion:
        raise ValueError(
            f"model_request event {index} is missing prompt or completion token IDs"
        )
    if logprobs and len(logprobs) != len(completion):
        logprobs = []
    message = choice.get("message")
    tool_name = None
    tool_arguments = None
    observation = None
    if isinstance(message, dict):
        tool_calls = message.get("tool_calls")
        if isinstance(tool_calls, list) and tool_calls:
            function = (
                tool_calls[0].get("function")
                if isinstance(tool_calls[0], dict)
                else None
            )
            if isinstance(function, dict):
                tool_name = str(function.get("name") or "") or None
                tool_arguments = str(function.get("arguments") or "") or None
    if isinstance(request, dict):
        messages = request.get("messages")
        if isinstance(messages, list) and messages:
            last = messages[-1]
            if isinstance(last, dict) and last.get("role") == "tool":
                observation = str(last.get("content") or "") or None
    server = data.get("server")
    model_id = (
        str(server.get("model"))
        if isinstance(server, dict) and server.get("model")
        else str(response.get("model") or data.get("model") or "") or None
    )
    return (
        TraceStep(
            index=index,
            prompt_token_ids=prompt,
            completion_token_ids=completion,
            logprobs=logprobs,
            tool_name=tool_name,
            tool_arguments=tool_arguments,
            observation=observation,
            metadata={
                "native_event": "model_request",
                "model_id": model_id,
                "model_version": data.get("model_version"),
                "finish_reason": data.get("finish_reason")
                or choice.get("finish_reason"),
                "usage": json_safe(data.get("usage") or response.get("usage")),
                "latency_ms": data.get("latency_ms"),
            },
        ),
        model_id,
    )
