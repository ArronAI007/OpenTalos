from types import SimpleNamespace
from pathlib import Path

from integrations.agentlightning_hooks import OpenTalosAgentLightningHooks
from integrations.rllm_bridge import OpenTalosRLLMFlow, episode_to_open_talos


class _Reporter:
    def __init__(self) -> None:
        self.config = SimpleNamespace(agent_id="opentalos")
        self.reported = []

    def report(self, episodes):
        episodes = list(episodes)
        self.reported.extend(episodes)
        return {"accepted": len(episodes)}


def test_agentlightning_hook_converts_native_events() -> None:
    reporter = _Reporter()
    hooks = OpenTalosAgentLightningHooks(reporter)
    rollout = SimpleNamespace(
        rollout_id="rollout-1",
        input={"task_id": "task-1", "instruction": "solve"},
        metadata={"batch_idx": 2},
        status=SimpleNamespace(last_attempt_id="attempt-1"),
    )
    events = {
        "attempt-1": [
            SimpleNamespace(
                event_type="model_request",
                data={
                    "model_version": 3,
                    "request": {
                        "messages": [{"role": "user", "content": "solve"}]
                    },
                    "response": {
                        "model": "qwen",
                        "prompt_token_ids": [1, 2],
                        "choices": [
                            {
                                "token_ids": [3, 4],
                                "finish_reason": "stop",
                                "message": {
                                    "role": "assistant",
                                    "content": "ok",
                                },
                                "logprobs": {
                                    "content": [
                                        {"logprob": -0.1},
                                        {"logprob": -0.2},
                                    ]
                                },
                            }
                        ],
                    },
                    "usage": {"completion_tokens": 2},
                },
            ),
            SimpleNamespace(
                event_type="reward",
                data={"value": 1.0, "source": "evaluator"},
            ),
        ]
    }
    hooks.on_succeeded(rollout, events, SimpleNamespace())
    assert len(reporter.reported) == 1
    episode = reporter.reported[0]
    assert episode.task_id == "task-1"
    assert episode.model_id == "qwen"
    assert episode.final_reward == 1.0
    assert episode.steps[0].completion_token_ids == [3, 4]
    assert episode.steps[0].logprobs == [-0.1, -0.2]


def test_rllm_flow_wraps_native_episode_and_reports() -> None:
    step = SimpleNamespace(
        id="step-1",
        prompt_ids=[1, 2],
        response_ids=[3],
        logprobs=[-0.1],
        action=None,
        observation="tool output",
        metadata={"turn": 0},
        weight_version=4,
    )
    trajectory = SimpleNamespace(
        uid="trajectory-1",
        name="solver",
        steps=[step],
        reward=0.75,
        signals={"format": 1.0},
    )
    episode = SimpleNamespace(
        id="task-1:0",
        task={"id": "task-1"},
        trajectories=[trajectory],
        metrics={},
        metadata={"dataset": "test"},
        termination_reason=SimpleNamespace(value="completed"),
    )
    converted = episode_to_open_talos(
        episode,
        task={"id": "task-1"},
        model_id="qwen",
        agent_id="opentalos",
    )
    assert len(converted) == 1
    assert converted[0].final_reward == 0.75
    assert converted[0].steps[0].prompt_token_ids == [1, 2]

    reporter = _Reporter()
    flow = OpenTalosRLLMFlow(
        SimpleNamespace(run=lambda task, config: episode),
        reporter=reporter,
    )
    result = flow.run(
        SimpleNamespace(id="task-1"),
        SimpleNamespace(model="qwen"),
    )
    assert result is episode
    assert reporter.reported[0].task_id == "task-1"


def test_agentlightning_hook_is_discoverable_by_native_loader(
    monkeypatch,
) -> None:
    from agentlightning.hooks import load_hooks

    monkeypatch.setenv("AGENTRL_EPISODE_ENDPOINT", "http://control.test/episodes")
    hook_path = (
        Path(__file__).resolve().parents[1]
        / "integrations"
        / "agentlightning_hooks.py"
    )
    hooks = load_hooks(str(hook_path))
    assert type(hooks).__name__ == "OpenTalosAgentLightningHooks"
    from agentlightning.hooks import RolloutHooks

    assert isinstance(hooks, RolloutHooks)
