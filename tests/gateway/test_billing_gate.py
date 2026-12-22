"""Gateway BillingGate precheck/settle/release integration (017 US2 T021/T025)."""

from __future__ import annotations

import httpx
import pytest

from apps.gateway.main import create_app
from billing_platform.service import BillingService, attach_billing_context, release_billing_context
from gateway.service import GatewayService
from gateway.upstream import GatewayStream, GatewayUpstreamError
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


def _completion(payload, content="ok"):
    return {
        "id": "chatcmpl-test", "object": "chat.completion", "created": 1,
        "model": payload.get("model"),
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 100, "total_tokens": 200},
    }


class FakeUpstream:
    def __init__(self, *, fail=False, stream_error=False):
        self.calls = 0
        self.fail = fail
        self.stream_error = stream_error

    async def complete(self, resolved, payload):
        self.calls += 1
        if self.fail:
            raise GatewayUpstreamError(503, "upstream down")
        return _completion(payload)

    async def stream(self, resolved, payload):
        self.calls += 1

        async def body():
            yield 'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
            if self.stream_error:
                raise GatewayUpstreamError(503, "stream broken")
            yield 'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":100,"completion_tokens":200}}\n\n'
            yield "data: [DONE]\n\n"

        return GatewayStream(status_code=200, body=body())


def _setup(tmp_path, monkeypatch, upstream, *, fund=10_000_000, price=True):
    db = tmp_path / "gateway.db"
    monkeypatch.setenv("OPENTALOS_DB_PATH", str(db))
    monkeypatch.delenv("OPENTALOS_BILLING_ENABLED", raising=False)
    store = ControlPlaneStore(db)
    account = store.create_account(
        provider="openai", name="Primary", backend="openai-compatible",
        base_url="https://example.test/v1", api_key="secret",
    )
    store.replace_models(
        account["id"],
        [ModelDescriptor("gpt-4o", "GPT-4o", "openai-chat", 128000, True, False, "provider")],
    )
    billing = BillingService(db, control_store=store)
    tenant_id = billing.default_tenant_id()
    if fund:
        billing.wallet.adjust(tenant_id, amount_micros=fund, direction="credit", reason="seed", idempotency="seed")
    if price:
        billing.pricing.set_price(
            "openai/Primary/gpt-4o",
            input_per_mtok_micros=1_000_000,
            output_per_mtok_micros=1_000_000,
        )
    service = GatewayService(store, upstreams={"openai-compatible": upstream})
    app = create_app(service, billing_service=billing)
    return store, billing, tenant_id, service, app


def _body(model="openai/Primary/gpt-4o", stream=False):
    payload = {"model": model, "messages": [{"role": "user", "content": "hi"}]}
    if stream:
        payload["stream"] = True
    return payload


async def test_successful_request_settles_wallet_and_logs_charge(tmp_path, monkeypatch) -> None:
    upstream = FakeUpstream()
    store, billing, tenant_id, _service, app = _setup(tmp_path, monkeypatch, upstream)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/v1/chat/completions", headers={"X-Request-Id": "req-gate-1"}, json=_body()
        )
        assert response.status_code == 200
        assert response.headers["X-OpenTalos-Request-Id"] == "req-gate-1"
    row = billing.store._connect().execute(
        "SELECT * FROM billing_charges WHERE request_id = 'req-gate-1'"
    ).fetchone()
    assert row["status"] == "settled"
    assert row["charge_micros"] == 200
    assert row["tenant_id"] == tenant_id
    wallet = billing.wallet.get_wallet(tenant_id)
    assert wallet["balance_micros"] == 10_000_000 - 200
    assert wallet["frozen_micros"] == 0
    assert billing.wallet.verify_ledger(tenant_id)["ok"] is True


async def test_insufficient_balance_returns_402_without_calling_upstream(tmp_path, monkeypatch) -> None:
    upstream = FakeUpstream()
    store, billing, tenant_id, _service, app = _setup(tmp_path, monkeypatch, upstream, fund=0)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/v1/chat/completions", json=_body())
    assert response.status_code == 402
    body = response.json()
    assert body["error"]["class"] == "insufficient_balance"
    assert upstream.calls == 0
    assert billing.wallet.get_wallet(tenant_id)["balance_micros"] == 0
    assert billing.wallet.get_wallet(tenant_id)["frozen_micros"] == 0


async def test_unpriced_model_returns_400_without_calling_upstream(tmp_path, monkeypatch) -> None:
    upstream = FakeUpstream()
    store, billing, tenant_id, _service, app = _setup(tmp_path, monkeypatch, upstream, price=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/v1/chat/completions", json=_body())
    assert response.status_code == 400
    assert response.json()["error"]["class"] == "pricing_missing"
    assert upstream.calls == 0
    assert billing.store._connect().execute("SELECT COUNT(*) FROM billing_charges").fetchone()[0] == 0


async def test_upstream_failure_releases_reservation(tmp_path, monkeypatch) -> None:
    upstream = FakeUpstream(fail=True)
    store, billing, tenant_id, _service, app = _setup(tmp_path, monkeypatch, upstream)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/v1/chat/completions", headers={"X-Request-Id": "req-fail"}, json=_body())
    assert response.status_code == 502
    row = billing.store._connect().execute(
        "SELECT * FROM billing_charges WHERE request_id = 'req-fail'"
    ).fetchone()
    assert row["status"] == "released" and row["charge_micros"] == 0
    wallet = billing.wallet.get_wallet(tenant_id)
    assert wallet["frozen_micros"] == 0 and wallet["balance_micros"] == 10_000_000
    assert billing.wallet.verify_ledger(tenant_id)["ok"] is True


async def test_stream_success_settles_and_stream_error_releases(tmp_path, monkeypatch) -> None:
    upstream = FakeUpstream()
    store, billing, tenant_id, _service, app = _setup(tmp_path, monkeypatch, upstream)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/v1/chat/completions", headers={"X-Request-Id": "req-stream"}, json=_body(stream=True)
        )
        assert response.status_code == 200 and "data: [DONE]" in response.text
    row = billing.store._connect().execute(
        "SELECT * FROM billing_charges WHERE request_id = 'req-stream'"
    ).fetchone()
    assert row["status"] == "settled" and row["charge_micros"] == 300
    assert billing.wallet.get_wallet(tenant_id)["balance_micros"] == 10_000_000 - 300

    upstream_err = FakeUpstream(stream_error=True)
    store2, billing2, tenant2, _s2, app2 = _setup(tmp_path / "second", monkeypatch, upstream_err)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app2, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        response = await client.post(
            "/v1/chat/completions", headers={"X-Request-Id": "req-stream-err"}, json=_body(stream=True)
        )
    row2 = billing2.store._connect().execute(
        "SELECT * FROM billing_charges WHERE request_id = 'req-stream-err'"
    ).fetchone()
    assert row2["status"] == "released" and row2["charge_micros"] == 0
    assert billing2.wallet.get_wallet(tenant2)["frozen_micros"] == 0
    assert billing2.wallet.get_wallet(tenant2)["balance_micros"] == 10_000_000


async def test_stream_client_cancel_releases_reservation(tmp_path, monkeypatch) -> None:
    upstream = FakeUpstream()
    store, billing, tenant_id, service, _app = _setup(tmp_path, monkeypatch, upstream)
    payload = _body(stream=True)
    principal = billing.auth.local_principal()
    reservation = billing.precheck(principal, payload, "openai/Primary/gpt-4o", request_id="req-cancel")
    ctx: dict = {}
    attach_billing_context(ctx, billing, reservation)
    stream = await service.stream(
        payload, client="test", protocol="openai-chat", request_id="req-cancel", request_context=ctx
    )
    iterator = stream.body.__aiter__()
    await iterator.__anext__()
    await iterator.aclose()
    row = billing.store._connect().execute(
        "SELECT * FROM billing_charges WHERE request_id = 'req-cancel'"
    ).fetchone()
    assert row["status"] == "released"
    wallet = billing.wallet.get_wallet(tenant_id)
    assert wallet["frozen_micros"] == 0 and wallet["balance_micros"] == 10_000_000


async def test_billing_disabled_preserves_existing_behavior(tmp_path, monkeypatch) -> None:
    upstream = FakeUpstream()
    store, billing, tenant_id, _service, _app = _setup(tmp_path, monkeypatch, upstream, price=False)
    app = create_app(GatewayService(store, upstreams={"openai-compatible": upstream}))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/v1/chat/completions", json=_body())
    assert response.status_code == 200
    assert upstream.calls == 1
    assert billing.store._connect().execute("SELECT COUNT(*) FROM billing_charges").fetchone()[0] == 0


class UsageThenBlockUpstream:
    def __init__(self) -> None:
        self.release = __import__("asyncio").Event()

    async def complete(self, resolved, payload):
        raise AssertionError("not used")

    async def stream(self, resolved, payload):
        release = self.release

        async def body():
            yield (
                'data: {"choices":[{"delta":{"content":"hi"}}],'
                '"usage":{"prompt_tokens":100,"completion_tokens":50}}\n\n'
            )
            await release.wait()
            yield "data: [DONE]\n\n"

        return GatewayStream(status_code=200, body=body())


async def test_stream_cancel_with_partial_usage_settles_used_tokens(tmp_path, monkeypatch) -> None:
    upstream = UsageThenBlockUpstream()
    store, billing, tenant_id, service, _app = _setup(tmp_path, monkeypatch, upstream)
    payload = _body(stream=True)
    principal = billing.auth.local_principal()
    reservation = billing.precheck(principal, payload, "openai/Primary/gpt-4o", request_id="req-partial")
    ctx: dict = {}
    attach_billing_context(ctx, billing, reservation)
    stream = await service.stream(
        payload, client="test", protocol="openai-chat", request_id="req-partial", request_context=ctx
    )
    iterator = stream.body.__aiter__()
    await iterator.__anext__()
    await iterator.aclose()
    row = billing.store._connect().execute(
        "SELECT * FROM billing_charges WHERE request_id = 'req-partial'"
    ).fetchone()
    assert row["status"] == "settled"
    assert row["charge_micros"] == 150  # 100 input + 50 output at 1_000_000 micros/mtok
    wallet = billing.wallet.get_wallet(tenant_id)
    assert wallet["frozen_micros"] == 0 and wallet["balance_micros"] == 10_000_000 - 150
