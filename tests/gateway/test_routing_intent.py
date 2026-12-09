"""Keyword intent routing inside a routing group."""

from __future__ import annotations

from pathlib import Path

from gateway.routing import RoutingEngine
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


def _seed(tmp_path: Path) -> ControlPlaneStore:
    store = ControlPlaneStore(tmp_path / "chat.db")
    for name in ("primary", "secondary"):
        account = store.create_account(
            provider="openai", name=name, backend="openai-compatible", api_key="sk-x"
        )
        store.replace_models(
            account["id"],
            [
                ModelDescriptor(
                    model_id=f"m-{name}", display_name=name, protocol="openai-chat",
                    context_window=1000, supports_tools=True, supports_thinking=False,
                    source="manual",
                )
            ],
        )
    store.create_routing_group(
        name="work",
        mode="order",
        members=[
            {"target": "openai/primary/m-primary", "weight": 1},
            {"target": "openai/secondary/m-secondary", "weight": 1},
        ],
    )
    store.add_routing_intent(
        "work", name="review", keywords="review,审查", target="openai/secondary/m-secondary"
    )
    return store


def test_prompt_intent_promotes_matching_member(tmp_path: Path) -> None:
    store = _seed(tmp_path)
    decision = RoutingEngine(store).decide(
        "group/work", prompt="please review this diff"
    )
    assert decision.candidates[0].model_id == "m-secondary"
    assert decision.trace["intent"] == "review"
    plain = RoutingEngine(store).decide("group/work", prompt="hello")
    assert plain.candidates[0].model_id == "m-primary"
    assert plain.trace["intent"] is None


def test_explicit_classifier_intent_promotes_member(tmp_path: Path) -> None:
    store = _seed(tmp_path)
    decision = RoutingEngine(store).decide("group/work", intent="review")
    assert decision.candidates[0].model_id == "m-secondary"
    assert decision.trace["intent"] == "review"


async def test_service_classifier_calls_the_intent_model(tmp_path: Path) -> None:
    from gateway.service import GatewayService

    store = ControlPlaneStore(tmp_path / "chat.db")
    account = store.create_account(
        provider="openai", name="classifier", backend="mock", api_key="sk-x"
    )
    store.replace_models(
        account["id"],
        [ModelDescriptor(
            model_id="small", display_name="small", protocol="mock",
            context_window=1000, supports_tools=False, supports_thinking=False, source="manual",
        )],
    )
    store.create_routing_group(
        name="work", mode="order",
        members=[{"target": "openai/classifier/small", "weight": 1}],
    )
    store.add_routing_intent("work", name="review", keywords="x", target="openai/classifier/small")
    store.update_routing_group("work", intent_model="openai/small")

    class FakeUpstream:
        async def complete(self, resolved, payload):
            return {"choices": [{"message": {"content": "review"}}]}

    service = GatewayService(store, upstreams={"mock": FakeUpstream()})
    intent = await service._classify_intent(
        "group/work", {"messages": [{"role": "user", "content": "please review"}]}
    )
    assert intent == "review"
