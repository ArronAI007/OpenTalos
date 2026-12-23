"""Gateway streaming guardrail integration (020 US3 stream and billing)."""

from __future__ import annotations

import json

import httpx
from billing_platform.service import BillingService
from gateway.service import GatewayService
from gateway_access.store import GatewayAccessStore
from governance_platform.service import GovernanceService
from guardrail_platform.service import GuardrailService
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor

from apps.gateway.main import create_app

MODEL = "openai/Primary/gpt-4o"


class StreamUpstream:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.calls = 0

    def _sse(self, delta, finish=None):
        event = {"id": "chatcmpl-s", "object": "chat.completion.chunk", "created": 1,
                 "model": "gpt-4o", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    async def complete(self, resolved, payload):
        raise AssertionError("not used")

    async def stream(self, resolved, payload):
        self.calls += 1
        chunks = list(self.chunks)

        async def body():
            for chunk in chunks:
                yield self._sse({"content": chunk})
            yield 'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":100,"completion_tokens":200}}\n\n'
            yield "data: [DONE]\n\n"

        return type("Stream", (), {"status_code": 200, "body": body()})()


async def _setup(tmp_path, monkeypatch, chunks, *, policy_data=None, rule_data=None, plan_overrides=None):
    db = tmp_path / f"stream-{len(''.join(chunks))}-{len(str(policy_data))}.db"
    monkeypatch.setenv("OPENTALOS_DB_PATH", str(db))
    monkeypatch.delenv("OPENTALOS_BILLING_ENABLED", raising=False)
    store = ControlPlaneStore(db)
    account = store.create_account(
        provider="openai", name="Primary", backend="openai-compatible",
        base_url="https://example.test/v1", api_key="secret",
    )
    store.replace_models(account["id"], [
        ModelDescriptor("gpt-4o", "GPT-4o", "openai-chat", 128000, True, False, "provider")
    ])
    billing = BillingService(db, control_store=store)
    access = GatewayAccessStore(db)
    governance = GovernanceService(db, billing=billing, access_store=access)
    guardrail = GuardrailService(db, billing=billing)
    tenant = billing.store.default_tenant()
    billing.wallet.adjust(tenant["id"], amount_micros=1_000_000, direction="credit", reason="seed", idempotency="seed")
    billing.pricing.set_price(MODEL, input_per_mtok_micros=1_000_000, output_per_mtok_micros=1_000_000)
    plan_data = {"code": "stream", "name": "Stream", "allowed_models": ["openai/*"]}
    plan_data.update(plan_overrides or {})
    plan = governance.create_plan(plan_data)
    governance.assign_plan(tenant["id"], plan["id"])
    if policy_data is not None:
        policy = guardrail.create_policy(tenant["id"], {"enabled": True, **policy_data})
        if rule_data:
            guardrail.create_rule(policy["id"], tenant["id"], rule_data)
    key = access.create_key(name="stream-key", scopes=["chat.read"], tenant_id=tenant["id"])
    upstream = StreamUpstream(chunks)
    app = create_app(
        GatewayService(store, upstreams={"openai-compatible": upstream}),
        access_store=access, billing_service=billing, governance_service=governance,
        guardrail_service=guardrail,
    )
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return client, guardrail, billing, governance, upstream, tenant, {"Authorization": f"Bearer {key['key']}"}


def _sse_text(body: str) -> str:
    texts = []
    for line in body.splitlines():
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if raw == "[DONE]":
            continue
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        for choice in event.get("choices") or []:
            delta = choice.get("delta") or {}
            if isinstance(delta.get("content"), str):
                texts.append(delta["content"])
    return "".join(texts)


async def test_stream_redact_cross_chunk_and_normal_billing(tmp_path, monkeypatch) -> None:
    client, guardrail, billing, governance, upstream, tenant, headers = await _setup(
        tmp_path, monkeypatch,
        ["key sk-abcdefghij", "klmnopqrstuvwx end"],
        policy_data={"name": "StreamRedact", "stage": "response"},
        rule_data={"name": "Keys", "category": "credentials", "match_type": "builtin", "action": "redact"},
    )
    try:
        response = await client.post("/v1/chat/completions", headers=headers, json={
            "model": MODEL, "messages": [{"role": "user", "content": "hi"}], "stream": True,
        })
        assert response.status_code == 200, response.text
        text = _sse_text(response.text)
        assert "[REDACTED:credentials]" in text
        assert "sk-abcdefghijklmnopqrstuvwx" not in text and "sk-abcdefghij" not in text
        assert "[DONE]" in response.text
        assert upstream.calls == 1
        with billing.store._connect() as connection:
            charge = connection.execute("SELECT * FROM billing_charges ORDER BY created_at DESC LIMIT 1").fetchone()
        assert charge["status"] == "settled" and charge["charge_micros"] > 0
        usage = governance.usage(tenant["id"])
        assert usage["quotas"]["requests"]["used"] == 1 and usage["quotas"]["tokens"]["used"] == 300
        events = guardrail.query_events(tenant["id"], stage="response")
        assert events["summary"]["by_action"].get("redact", 0) >= 1
        assert "sk-abcdefghijklmnopqrstuvwx" not in str(events)
    finally:
        await client.aclose()


async def test_stream_block_terminates_protocol_and_releases_concurrency(tmp_path, monkeypatch) -> None:
    client, guardrail, billing, governance, upstream, tenant, headers = await _setup(
        tmp_path, monkeypatch,
        ["hate ", "speech"],
        policy_data={"name": "StreamBlock", "stage": "response", "fail_mode": "fail_closed",
                     "stream_buffer_chars": 64},
        rule_data={"name": "Hate", "category": "hate", "match_type": "builtin", "action": "block"},
        plan_overrides={"max_concurrency": 1},
    )
    try:
        response = await client.post("/v1/chat/completions", headers=headers, json={
            "model": MODEL, "messages": [{"role": "user", "content": "hi"}], "stream": True,
        })
        assert response.status_code == 200, response.text
        assert "guardrail_blocked" in response.text
        assert "hate speech" not in _sse_text(response.text)
        assert "[DONE]" in response.text
        assert upstream.calls == 1
        with billing.store._connect() as connection:
            charges = connection.execute("SELECT status, charge_micros FROM billing_charges").fetchall()
        assert all(row["status"] == "released" for row in charges)
        usage = governance.usage(tenant["id"])
        assert usage["quotas"]["requests"]["used"] == 1
        assert usage["quotas"]["tokens"]["used"] == 0
        assert billing.wallet.get_wallet(tenant["id"])["balance_micros"] == 1_000_000
        events = guardrail.query_events(tenant["id"], stage="response")
        assert events["summary"]["by_action"].get("block") == 1
        with governance.store._connect() as connection:
            lease = connection.execute("SELECT status FROM governance_leases ORDER BY admitted_at DESC LIMIT 1").fetchone()
        assert lease["status"] == "failed"
        # concurrency slot released -> next request succeeds
        upstream.chunks = ["hello"]
        second = await client.post("/v1/chat/completions", headers=headers, json={
            "model": MODEL, "messages": [{"role": "user", "content": "hi"}], "stream": True,
        })
        assert second.status_code == 200, second.text
        assert "hello" in _sse_text(second.text)
    finally:
        await client.aclose()


async def test_stream_partial_delivery_billing_and_protocol_error_events(tmp_path, monkeypatch) -> None:
    safe = "a" * 120
    client, guardrail, billing, governance, _upstream, tenant, headers = await _setup(
        tmp_path, monkeypatch,
        [safe, "hate ", "speech"],
        policy_data={"name": "Partial", "stage": "response", "stream_buffer_chars": 64},
        rule_data={"name": "Hate", "category": "hate", "match_type": "builtin", "action": "block"},
    )
    try:
        response = await client.post("/v1/chat/completions", headers=headers, json={
            "model": MODEL, "messages": [{"role": "user", "content": "hi"}], "stream": True,
        })
        assert response.status_code == 200
        text = _sse_text(response.text)
        assert "guardrail_blocked" in response.text
        assert "hate speech" not in text
        assert set(text) == {"a"}
        delivered = len(text)
        expected_tokens = max(1, (delivered + 3) // 4)
        with billing.store._connect() as connection:
            charge = connection.execute("SELECT * FROM billing_charges ORDER BY created_at DESC LIMIT 1").fetchone()
        assert charge["status"] == "settled"
        assert charge["input_tokens"] == 0 and charge["output_tokens"] == expected_tokens
        usage = governance.usage(tenant["id"])
        assert usage["quotas"]["tokens"]["used"] == expected_tokens
        assert usage["quotas"]["requests"]["used"] == 1
        assert billing.wallet.get_wallet(tenant["id"])["balance_micros"] < 1_000_000
        assert guardrail.query_events(tenant["id"], stage="response")["summary"]["by_action"].get("block") == 1
    finally:
        await client.aclose()
    # Anthropic Messages stream terminal event contract
    client2, _g2, _b2, _gov2, _up2, _t2, headers2 = await _setup(
        tmp_path / "anth", monkeypatch, ["hate speech"],
        policy_data={"name": "Anth", "stage": "response", "stream_buffer_chars": 64},
        rule_data={"name": "Hate", "category": "hate", "match_type": "builtin", "action": "block"},
    )
    try:
        messages = await client2.post("/v1/messages", headers=headers2, json={
            "model": MODEL, "max_tokens": 10, "stream": True,
            "messages": [{"role": "user", "content": "hi"}],
        })
        assert messages.status_code == 200, messages.text
        assert "event: error" in messages.text and "guardrail_blocked" in messages.text
    finally:
        await client2.aclose()


async def test_stream_block_protocol_shapes_for_responses_and_gemini(tmp_path, monkeypatch) -> None:
    client, _guardrail, _billing, _governance, upstream, _tenant, headers = await _setup(
        tmp_path / "proto", monkeypatch, ["hate speech"],
        policy_data={"name": "ProtoStream", "stage": "response", "stream_buffer_chars": 64},
        rule_data={"name": "Hate", "category": "hate", "match_type": "builtin", "action": "block"},
    )
    try:
        responses = await client.post("/v1/responses", headers=headers, json={
            "model": MODEL, "input": "hi", "stream": True,
        })
        assert responses.status_code == 200, responses.text
        assert "event: error" in responses.text and "guardrail_blocked" in responses.text
        assert "hate speech" not in responses.text
        gemini = await client.post(f"/v1beta/models/{MODEL}:streamGenerateContent", headers=headers, json={
            "contents": [{"role": "user", "parts": [{"text": "hi"}]}],
        })
        assert gemini.status_code == 200, gemini.text
        assert "GUARDRAIL_BLOCKED" in gemini.text and "hate speech" not in gemini.text
        assert upstream.calls == 2
    finally:
        await client.aclose()
