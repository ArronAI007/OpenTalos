"""Guardrail events, test endpoint, config and retention (020 US5 T030)."""

from __future__ import annotations

import datetime

from guardrail_platform.errors import GuardrailError


def _policy(guardrail, tenant_id, **overrides):
    data = {
        "name": "EventPolicy", "enabled": True, "stage": "both",
        "fail_mode": "fail_closed", "stream_buffer_chars": 512,
    }
    data.update(overrides)
    policy = guardrail.create_policy(tenant_id, data)
    guardrail.create_rule(policy["id"], tenant_id, {
        "name": "Hate", "category": "hate", "match_type": "builtin", "action": "block",
    })
    guardrail.create_rule(policy["id"], tenant_id, {
        "name": "Keys", "category": "credentials", "match_type": "builtin", "action": "redact",
    })
    return policy


async def test_event_recording_query_summary_export_and_retention(guardrail_env) -> None:
    guardrail, billing, _access, _privacy, _plugins, _db = guardrail_env
    tenant = billing.store.default_tenant()
    _policy(guardrail, tenant["id"])
    blocked = await guardrail.evaluate_request(
        tenant["id"], {"messages": [{"role": "user", "content": "hate speech"}]},
        model="openai/gpt-4o", request_id="req-e1",
    )
    assert blocked["decision"] == "block"
    redacted = await guardrail.evaluate_request(
        tenant["id"], {"messages": [{"role": "user", "content": "key sk-abcdefghijklmnopqrstuvwx"}]},
        model="openai/gpt-4o", request_id="req-e2",
    )
    assert redacted["decision"] == "redact"
    allowed = await guardrail.evaluate_response(
        tenant["id"], {"choices": [{"message": {"content": "hello"}}]},
        model="openai/gpt-4o", request_id="req-e3",
    )
    assert allowed["decision"] == "allow"
    result = guardrail.query_events(tenant["id"])
    assert result["total"] >= 3
    assert result["summary"]["by_action"].get("block") == 1
    assert result["summary"]["by_action"].get("redact") == 1
    assert result["summary"]["by_action"].get("allow") == 1
    assert result["summary"]["by_stage"].get("request", 0) >= 2
    assert result["summary"]["by_category"].get("hate") == 1
    assert "sk-abcdefghijklmnopqrstuvwx" not in str(result)
    assert "hate speech" not in str(result)
    filtered = guardrail.query_events(tenant["id"], category="hate", action="block", stage="request")
    assert len(filtered["events"]) == 1 and filtered["events"][0]["request_id"] == "req-e1"
    try:
        guardrail.query_events(tenant["id"], category="bogus")
    except GuardrailError as error:
        assert error.code == "invalid_guardrail_filter"
    else:
        raise AssertionError("expected invalid filter")
    exported = guardrail.export_events(tenant["id"], category="credentials")
    assert exported and all(e["category"] == "credentials" for e in exported)
    # retention cleanup removes expired events but keeps policies/audit
    old = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=200)).replace(microsecond=0).isoformat()
    with guardrail.store.tx() as connection:
        connection.execute(
            "UPDATE guardrail_events SET created_at = ? WHERE request_id = 'req-e1'", (old,)
        )
        before_policies = connection.execute("SELECT COUNT(*) FROM guardrail_policies").fetchone()[0]
    purged = guardrail.check_schedule()
    assert purged["purged"] >= 1
    remaining = guardrail.query_events(tenant["id"])
    assert all(e["request_id"] != "req-e1" for e in remaining["events"])
    with guardrail.store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM guardrail_policies").fetchone()[0] == before_policies
        assert connection.execute("SELECT COUNT(*) FROM tenant_audit_log WHERE tenant_id = ?", (tenant["id"],)).fetchone()[0] > 0


async def test_test_endpoint_no_persistence_and_config_errors(guardrail_env) -> None:
    guardrail, billing, _access, privacy, _plugins, db = guardrail_env
    tenant = billing.store.default_tenant()
    _policy(guardrail, tenant["id"])
    before_events = guardrail.query_events(tenant["id"])["total"]
    with billing.store._connect() as connection:
        before_audit = connection.execute(
            "SELECT COUNT(*) FROM tenant_audit_log WHERE tenant_id = ?", (tenant["id"],)
        ).fetchone()[0]
    result = await guardrail.test_evaluate(tenant["id"], "hate speech and sk-abcdefghijklmnopqrstuvwx")
    assert result["decision"] == "block" and result["provider_used"] is False
    assert result["provider_error"] is None
    assert result["redacted_preview"]
    assert "sk-abcdefghijklmnopqrstuvwx" not in str(result["redacted_preview"])
    assert guardrail.query_events(tenant["id"])["total"] == before_events
    with billing.store._connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM tenant_audit_log WHERE tenant_id = ?", (tenant["id"],)
        ).fetchone()[0] == before_audit
        assert connection.execute("SELECT COUNT(*) FROM privacy_placeholders").fetchone()[0] == 0
    try:
        await guardrail.test_evaluate(tenant["id"], "")
    except GuardrailError as error:
        assert error.code == "guardrail_test_too_large"
    else:
        raise AssertionError("expected test size error")
    guardrail.update_config({"max_scan_chars": 2000})
    try:
        await guardrail.test_evaluate(tenant["id"], "x" * 3000)
    except GuardrailError as error:
        assert error.code == "guardrail_test_too_large"
    else:
        raise AssertionError("expected test size error")
    # provider_used true and provider error safe when use_provider and no provider configured
    use_provider = await guardrail.test_evaluate(tenant["id"], "hello", use_provider=True)
    assert use_provider["provider_used"] is False and use_provider["provider_error"] is None
    config = guardrail.update_config({"max_scan_chars": 2000, "external_provider_allowed": False})
    assert config["max_scan_chars"] == 2000 and config["external_provider_allowed"] is False
    for bad in ({"unknown": 1}, {"max_scan_chars": 100}, {"external_provider_allowed": "no"}):
        try:
            guardrail.update_config(bad)
        except GuardrailError as error:
            assert error.code == "invalid_guardrail_config"
        else:
            raise AssertionError("expected invalid config")
    assert privacy is not None and db is not None
