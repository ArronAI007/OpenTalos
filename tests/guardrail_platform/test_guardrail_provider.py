"""External moderation provider HTTP/plugin, privacy preview and failure modes (020 US4)."""

from __future__ import annotations

import json

import httpx
import pytest
from guardrail_platform.errors import GuardrailError
from guardrail_platform.provider import ProviderError, validate_public_url
from privacy.store import PrivacyRule


class Runner:
    def __init__(self, payload):
        self.payload = payload
        self.requests = []

    async def run(self, manifest, request):
        self.requests.append(request)
        return self.payload


def _enable_provider(guardrail, tenant_id, *, endpoint="https://moderation.example.test/check", **overrides):
    data = {
        "provider_name": "Mock Moderation", "provider_type": "http", "endpoint": endpoint,
        "credential": "provider-secret", "timeout_seconds": 5, "confidence_threshold": 0.5,
        "enabled": True, "outbound_ack": True, "send_raw_content": False,
    }
    data.update(overrides)
    return guardrail.upsert_provider(tenant_id, data)


def _provider_policy(guardrail, tenant_id, *, fail_mode="fail_closed", **rule_overrides):
    policy = guardrail.create_policy(tenant_id, {
        "name": "Provider Policy", "enabled": True, "stage": "both",
        "fail_mode": fail_mode, "stream_buffer_chars": 512,
    })
    rule = {
        "name": "Provider Hate", "category": "hate", "match_type": "provider",
        "action": "block", "stage": "both", "threshold": 0.8,
    }
    rule.update(rule_overrides)
    guardrail.create_rule(policy["id"], tenant_id, rule)
    return policy


def test_provider_config_encryption_consent_and_rename_decrypt(guardrail_env) -> None:
    guardrail, billing, _access, _privacy, _plugins, db = guardrail_env
    tenant = billing.store.default_tenant()
    guardrail.provider_client.resolver = lambda host, port: ["93.184.216.34"]
    with pytest.raises(GuardrailError) as no_ack:
        _enable_provider(guardrail, tenant["id"], outbound_ack=False)
    assert no_ack.value.code == "outbound_ack_required"
    with pytest.raises(GuardrailError) as no_raw_confirm:
        _enable_provider(guardrail, tenant["id"], send_raw_content=True, confirm_send_raw=False)
    assert no_raw_confirm.value.code == "raw_consent_required"
    public = _enable_provider(guardrail, tenant["id"])
    assert public["credential_set"] is True and "credential_encrypted" not in public
    with db._connect() if hasattr(db, "_connect") else __import__("sqlite3").connect(db) as connection:
        row = connection.execute(
            "SELECT credential_encrypted, send_raw_content FROM guardrail_provider_configs WHERE tenant_id = ?",
            (tenant["id"],),
        ).fetchone()
    assert row[0] != "provider-secret" and "provider-secret" not in str(row)
    # rename provider keeps decryptable credential
    renamed = _enable_provider(guardrail, tenant["id"], provider_name="Renamed Provider")
    assert renamed["provider_name"] == "Renamed Provider"
    raw_row = guardrail._provider_row(tenant["id"])
    assert guardrail.provider_client.decrypt_credential(tenant["id"], raw_row["credential_encrypted"]) == "provider-secret"
    # explicit raw consent grant/revoke audit
    raw = _enable_provider(
        guardrail, tenant["id"], send_raw_content=True, confirm_send_raw=True
    )
    assert raw["send_raw_content"] is True and raw["raw_ack_by_member_id"] is not None
    revoked = _enable_provider(guardrail, tenant["id"], send_raw_content=False)
    assert revoked["send_raw_content"] is False and revoked["raw_ack_by_member_id"] is None
    with billing.store._connect() as connection:
        actions = [r["action"] for r in connection.execute(
            "SELECT action FROM tenant_audit_log WHERE tenant_id = ?", (tenant["id"],)
        )]
    assert "guardrail.provider.raw_consent_granted" in actions
    assert "guardrail.provider.raw_consent_revoked" in actions
    assert not any("provider-secret" in str(r) for r in actions)


class Handler:
    def __init__(self, response=None, status=200, raw_body=None):
        self.response = response or {"results": [{"index": 0, "categories": [{"category": "hate", "confidence": 0.95}]}]}
        self.status = status
        self.raw_body = raw_body
        self.requests = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append({"json": json.loads(request.content), "headers": dict(request.headers), "url": str(request.url)})
        if self.raw_body is not None:
            return httpx.Response(self.status, content=self.raw_body)
        return httpx.Response(self.status, json=self.response)


def _setup_http(guardrail_env, handler):
    guardrail, billing, _access, privacy, _plugins, db = guardrail_env
    tenant = billing.store.default_tenant()
    guardrail.provider_client.transport = httpx.MockTransport(handler)
    guardrail.provider_client.resolver = lambda host, port: ["93.184.216.34"]
    privacy.update_settings(enabled=True, fail_closed=True)
    privacy.save_rule(PrivacyRule(
        id="email_test", title="Email", pattern=r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
        action="mask", category="contact",
    ))
    return guardrail, billing, tenant, privacy, _plugins, db


async def test_provider_default_privacy_preview_raw_consent_threshold_and_events(guardrail_env) -> None:
    handler = Handler()
    guardrail, _billing, tenant, _privacy, _plugins, db = _setup_http(guardrail_env, handler)
    _enable_provider(guardrail, tenant["id"], confidence_threshold=0.5)
    policy = _provider_policy(guardrail, tenant["id"])
    payload = {"messages": [{"role": "user", "content": "alice@example.com hatespeech"}]}
    result = await guardrail.evaluate_request(
        tenant["id"], payload, model="openai/gpt-4o", request_id="req-p1"
    )
    assert result["decision"] == "block" and result["provider_used"] is True
    sent = handler.requests[0]["json"]
    assert sent["texts"][0]["text"] == "[PRIVACY:pii] hatespeech"
    assert "alice@example.com" not in json.dumps(sent)
    assert payload["messages"][0]["content"] == "alice@example.com hatespeech"
    with db._connect() if hasattr(db, "_connect") else __import__("sqlite3").connect(db) as connection:
        placeholder_count = connection.execute("SELECT COUNT(*) FROM privacy_placeholders").fetchone()[0]
    assert placeholder_count == 0
    assert handler.requests[0]["headers"]["authorization"] == "Bearer provider-secret"
    # global threshold raises effective threshold above rule threshold? rule 0.8 vs provider 0.5 -> hit.
    # Set global 0.99 -> 0.95 no longer hits.
    _enable_provider(guardrail, tenant["id"], confidence_threshold=0.99)
    low = await guardrail.evaluate_request(
        tenant["id"], payload, model="openai/gpt-4o", request_id="req-p2"
    )
    assert low["decision"] == "allow"
    # raw consent sends original PII
    _enable_provider(
        guardrail, tenant["id"], confidence_threshold=0.99,
        send_raw_content=True, confirm_send_raw=True,
    )
    raw_result = await guardrail.evaluate_request(
        tenant["id"], payload, model="openai/gpt-4o", request_id="req-p3"
    )
    assert raw_result["decision"] == "allow"
    assert handler.requests[-1]["json"]["texts"][0]["text"] == "alice@example.com hatespeech"
    events = guardrail.query_events(tenant["id"])
    assert events["summary"]["by_action"].get("block") == 1
    assert any(e["request_id"] == "req-p1" and e["source"] == "external" for e in events["events"])
    assert "alice@example.com" not in json.dumps(events)
    assert policy["id"]


async def test_provider_failures_fail_closed_open_ssrf_schema_and_health(guardrail_env) -> None:
    handler = Handler(status=500)
    guardrail, _billing, tenant, _privacy, _plugins, _db = _setup_http(guardrail_env, handler)
    _enable_provider(guardrail, tenant["id"])
    policy_closed = _provider_policy(guardrail, tenant["id"], fail_mode="fail_closed")
    payload = {"messages": [{"role": "user", "content": "hello"}]}
    closed = await guardrail.evaluate_request(
        tenant["id"], payload, model="openai/gpt-4o", request_id="req-f1"
    )
    assert closed["decision"] == "unavailable" and closed["reason"] == "provider_unavailable"
    assert guardrail.get_provider(tenant["id"])["health_status"] == "error"
    assert guardrail.get_provider(tenant["id"])["last_error"] == "http_500"
    guardrail.update_policy(policy_closed["id"], tenant["id"], {"fail_mode": "fail_open"})
    opened = await guardrail.evaluate_request(
        tenant["id"], payload, model="openai/gpt-4o", request_id="req-f2"
    )
    assert opened["decision"] == "allow" and any(w.get("code") == "guardrail_provider_unavailable" for w in opened["warnings"])
    events = guardrail.query_events(tenant["id"])
    results = events["summary"]["by_result"]
    assert results.get("provider_error", 0) >= 2 and results.get("fail_open") == 1 and results.get("fail_closed") == 1
    # success clears health
    handler.status = 200
    ok = await guardrail.evaluate_request(
        tenant["id"], payload, model="openai/gpt-4o", request_id="req-f3"
    )
    assert ok["decision"] == "block" and guardrail.get_provider(tenant["id"])["health_status"] == "ok"
    # SSRF literal and per-call private resolution
    for bad in ("http://127.0.0.1/x", "http://localhost/x", "http://user:pass@moderation.example.test/x",
                "ftp://moderation.example.test/x"):
        with pytest.raises(GuardrailError) as error:
            _enable_provider(guardrail, tenant["id"], endpoint=bad)
        assert error.value.code == "invalid_guardrail_provider"
    guardrail.provider_client.resolver = lambda host, port: ["10.0.0.5"]
    with pytest.raises(GuardrailError):
        _enable_provider(guardrail, tenant["id"], endpoint="https://evil.example.test/x")
    guardrail.provider_client.resolver = lambda host, port: ["93.184.216.34"]
    _enable_provider(guardrail, tenant["id"])
    # valid public URL passes helper
    assert validate_public_url("https://moderation.example.test/x", lambda h, p: ["93.184.216.34"]).startswith("https://")
    with pytest.raises(ProviderError):
        validate_public_url("http://10.1.2.3/x")
    # malformed provider response
    for raw in (
        b"not json",
        json.dumps({"results": [{"index": 0, "categories": [{"category": "unknown", "confidence": 0.9}]}]}).encode(),
        json.dumps({"results": [{"index": 0, "categories": [{"category": "hate", "confidence": 1.5}]}]}).encode(),
        json.dumps({"results": [{"index": 0, "categories": [{"category": "hate", "confidence": 0.9}]}], "extra": 1}).encode(),
    ):
        handler.raw_body = raw
        bad = await guardrail.evaluate_request(
            tenant["id"], payload, model="openai/gpt-4o", request_id="req-bad"
        )
        assert bad["decision"] == "allow"  # fail_open policy
        assert bad["warnings"]
        handler.raw_body = None


async def test_plugin_adapter_and_platform_disable(guardrail_env) -> None:
    guardrail, billing, _access, _privacy, _plugins, _db = guardrail_env
    tenant = billing.store.default_tenant()
    runner = Runner({"results": [{"index": 0, "categories": [{"category": "violence", "confidence": 0.95}]}]})
    guardrail.policies.plugin_validator = lambda plugin_id: True
    guardrail._validate_plugin = lambda plugin_id: True
    guardrail.provider_client.plugin_loader = lambda plugin_id: ({"id": plugin_id, "entrypoint": ["x"]}, runner)
    row = guardrail.upsert_provider(tenant["id"], {
        "provider_name": "Plugin Mod", "provider_type": "plugin", "plugin_id": "mod-plugin",
        "enabled": True, "outbound_ack": True, "timeout_seconds": 5,
        "confidence_threshold": 0.5, "send_raw_content": True, "confirm_send_raw": True,
    })
    assert row["provider_type"] == "plugin" and row["credential_set"] is False
    policy = guardrail.create_policy(tenant["id"], {"name": "Plugin Policy", "enabled": True})
    guardrail.create_rule(policy["id"], tenant["id"], {
        "name": "ProviderViolence", "category": "violence", "match_type": "provider",
        "action": "block", "threshold": 0.9,
    })
    result = await guardrail.evaluate_request(
        tenant["id"], {"messages": [{"role": "user", "content": "violent text"}]},
        model="m", request_id="req-plugin",
    )
    assert result["decision"] == "block" and result["provider_used"] is True
    assert runner.requests and runner.requests[0]["action"] == "moderate"
    assert runner.requests[0]["payload"]["texts"][0]["text"] == "violent text"
    # platform kill switch rejects saving provider
    guardrail.update_config({"external_provider_allowed": False})
    with pytest.raises(GuardrailError) as disabled:
        _enable_provider(guardrail, tenant["id"])
    assert disabled.value.code == "external_provider_disabled" and disabled.value.status_code == 403
