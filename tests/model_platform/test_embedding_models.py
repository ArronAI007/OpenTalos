"""Embedding model catalog, discovery, defaults, routing-group and config tests (021)."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from gateway.resolver import ModelResolutionError, ModelResolver
from gateway.routing import RoutingEngine, RoutingError
from model_platform.control_plane import (
    ControlPlaneConflictError,
    ControlPlaneStore,
    ControlPlaneValidationError,
)
from model_platform.discovery import (
    ModelDescriptor,
    ModelDiscovery,
    is_embedding_model_id,
)


def _account(store: ControlPlaneStore, name: str = "Primary", backend: str = "openai-compatible"):
    return store.create_account(
        provider="openai", name=name, backend=backend,
        base_url="https://example.test/v1", api_key="secret",
    )


def test_embedding_schema_migration_defaults_and_legacy_backfill(tmp_path) -> None:
    store = ControlPlaneStore(tmp_path / "control.db")
    account = _account(store)
    store.replace_models(account["id"], [
        ModelDescriptor("text-embedding-3-small", "Embedding", "openai-embedding", None,
                        False, False, "legacy"),
        ModelDescriptor("gpt-4o", "Chat", "openai-chat", 128000, True, False, "legacy"),
    ])
    models = {m["model_id"]: m for m in store.list_models(account_id=account["id"])}
    assert models["text-embedding-3-small"]["purpose"] == "embedding"
    assert models["gpt-4o"]["purpose"] == "chat"
    assert store.get_embedding_config() == {
        "max_inputs": 128, "max_chars_per_input": 32000, "max_total_chars": 256000,
    }
    # idempotent reopen keeps data and config
    again = ControlPlaneStore(tmp_path / "control.db")
    assert {m["model_id"]: m["purpose"] for m in again.list_models()} == {
        "text-embedding-3-small": "embedding", "gpt-4o": "chat",
    }
    with pytest.raises(ControlPlaneValidationError):
        again.update_embedding_config({"unknown": 1})
    with pytest.raises(ControlPlaneValidationError):
        again.update_embedding_config({"max_inputs": 0})
    with pytest.raises(ControlPlaneValidationError):
        again.update_embedding_config({"max_chars_per_input": 100, "max_total_chars": 50})
    assert again.update_embedding_config({"max_inputs": 64})["max_inputs"] == 64


def test_discovery_classifies_embedding_models_and_manual_override_merges(tmp_path) -> None:
    assert is_embedding_model_id("text-embedding-3-small")
    assert is_embedding_model_id("nomic-embed-text")
    assert not is_embedding_model_id("gpt-4o")
    handler = httpx.MockTransport(lambda _r: httpx.Response(200, json={"data": [
        {"id": "gpt-4o"}, {"id": "text-embedding-3-small"},
    ]}))
    descriptors = asyncio.run(ModelDiscovery().discover(
        {"backend": "openai-compatible", "base_url": "https://example.test/v1",
         "api_key": "secret"},
        transport=handler,
    ))
    by_id = {d.model_id: d for d in descriptors}
    assert by_id["text-embedding-3-small"].purpose == "embedding"
    assert by_id["text-embedding-3-small"].protocol == "openai-embedding"
    assert by_id["gpt-4o"].purpose == "chat"
    store = ControlPlaneStore(tmp_path / "control.db")
    account = _account(store)
    stored = store.replace_models(account["id"], descriptors)
    assert {m["model_id"]: m["purpose"] for m in stored} == {
        "gpt-4o": "chat", "text-embedding-3-small": "embedding",
    }
    # manual override survives a later discovery sync
    gpt = next(m for m in stored if m["model_id"] == "gpt-4o")
    updated = store.update_model(gpt["id"], purpose="embedding")
    assert updated["purpose"] == "embedding" and updated["source"] == "manual"
    refreshed = store.replace_models(account["id"], descriptors)
    by_id = {m["model_id"]: m for m in refreshed}
    assert by_id["gpt-4o"]["purpose"] == "embedding"
    assert by_id["gpt-4o"]["source"] == "manual"


def test_manual_models_defaults_and_account_constraints(tmp_path) -> None:
    store = ControlPlaneStore(tmp_path / "control.db")
    account = _account(store)
    added = store.add_model(account["id"], model_id="custom-embed", purpose="embedding")
    assert added["purpose"] == "embedding" and added["protocol"] == "openai-embedding"
    assert added["supports_tools"] is False and added["source"] == "manual"
    with pytest.raises(ControlPlaneConflictError):
        store.add_model(account["id"], model_id="custom-embed", purpose="embedding")
    chat = store.add_model(account["id"], model_id="gpt-4o", purpose="chat")
    with pytest.raises(ControlPlaneValidationError):
        store.set_default_model("embedding", account_id=account["id"], model_id="gpt-4o")
    store.set_default_model("embedding", account_id=account["id"], model_id="custom-embed")
    assert store.get_default_embedding_model()["model_id"] == "custom-embed"
    updated = store.update_model(chat["id"], purpose="embedding")
    assert updated["purpose"] == "embedding" and updated["protocol"] == "openai-embedding"
    assert store.update_model("missing", purpose="embedding") is None
    anthropic = _account(store, name="Claude", backend="anthropic")
    with pytest.raises(ControlPlaneValidationError):
        store.add_model(anthropic["id"], model_id="text-embedding-3-small", purpose="embedding")


def test_routing_group_purpose_validation_and_resolver_filtering(tmp_path) -> None:
    store = ControlPlaneStore(tmp_path / "control.db")
    account = _account(store)
    store.replace_models(account["id"], [
        ModelDescriptor("text-embedding-3-small", "Embedding", "openai-embedding", None,
                        False, False, "provider"),
        ModelDescriptor("gpt-4o", "Chat", "openai-chat", 128000, True, False, "provider"),
    ])
    with pytest.raises(ControlPlaneValidationError):
        store.create_routing_group(name="bad", mode="order",
                                   members=[{"target": "openai/Primary/gpt-4o"}],
                                   purpose="embedding")
    with pytest.raises(ControlPlaneValidationError):
        store.create_routing_group(name="bad-chat", mode="order",
                                   members=[{"target": "openai/Primary/text-embedding-3-small"}],
                                   purpose="chat")
    group = store.create_routing_group(
        name="embed", mode="order", purpose="embedding",
        members=[{"target": "openai/Primary/text-embedding-3-small"}],
    )
    assert group["purpose"] == "embedding"
    with pytest.raises(ControlPlaneValidationError):
        store.add_routing_intent("embed", name="x", keywords="hello", target="openai/Primary/gpt-4o")
    legacy = store.create_routing_group(
        name="legacy", mode="order",
        members=[{"target": "openai/Primary/gpt-4o"}, {"target": "group/missing"}],
    )
    assert legacy["purpose"] == "chat"
    with pytest.raises(ControlPlaneValidationError):
        store.update_routing_group("legacy", purpose="embedding")
    # resolver purpose filtering and mismatch
    resolver = ModelResolver(store)
    assert resolver.candidates("text-embedding-3-small", purpose="embedding")[0].purpose == "embedding"
    assert resolver.candidates("gpt-4o", purpose="chat")[0].purpose == "chat"
    with pytest.raises(ModelResolutionError) as mismatch:
        resolver.candidates("gpt-4o", purpose="embedding")
    assert mismatch.value.status_code == 400
    engine = RoutingEngine(store)
    decision = engine.decide("group/embed", purpose="embedding")
    assert decision.candidates[0].model_id == "text-embedding-3-small"
    with pytest.raises(RoutingError) as group_mismatch:
        engine.decide("group/embed", purpose="chat")
    assert group_mismatch.value.status_code == 400
    with pytest.raises(RoutingError):
        engine.decide("group/legacy", purpose="embedding")
