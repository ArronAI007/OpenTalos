"""Embedding request-stage guardrail engine/service tests (021 US4)."""

from __future__ import annotations


def _policy(guardrail, tenant_id, *, name="EmbedPolicy", fail_mode="fail_closed"):
    return guardrail.create_policy(
        tenant_id,
        {"name": name, "enabled": True, "stage": "request", "fail_mode": fail_mode},
    )


async def test_embedding_input_redact_batch_atomic_and_privacy_zero(guardrail_env) -> None:
    guardrail, billing, _access, privacy_store, _plugins, _db = guardrail_env
    tenant = billing.store.default_tenant()
    policy = _policy(guardrail, tenant["id"])
    guardrail.create_rule(policy["id"], tenant["id"], {
        "name": "Credentials", "category": "credentials", "match_type": "builtin",
        "action": "redact",
    })
    raw = "key sk-abcdefghijklmnopqrstuvwx"
    result = await guardrail.evaluate_request(
        tenant["id"], {"model": "m", "input": [raw, "hello"]},
        model="openai/Primary/text-embedding-3-small", request_id="emb-g1",
    )
    assert result["decision"] == "redact"
    assert "[REDACTED:credentials]" in result["payload"]["input"][0]
    assert raw not in str(result["payload"])
    assert result["payload"]["input"][1] == "hello"
    events = guardrail.query_events(tenant["id"])
    assert events["summary"]["by_action"].get("redact") == 1
    assert raw not in str(events)
    assert events["events"][0]["stage"] == "request"
    with privacy_store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM privacy_placeholders").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM privacy_audit").fetchone()[0] == 0
    # response-only rule does not affect embedding; block in one item means whole batch block
    block_policy = guardrail.create_policy(tenant["id"], {"name": "Block", "enabled": True, "stage": "both"})
    guardrail.create_rule(block_policy["id"], tenant["id"], {
        "name": "Hate", "category": "hate", "match_type": "builtin", "action": "block",
    })
    guardrail.create_rule(block_policy["id"], tenant["id"], {
        "name": "RespOnly", "category": "custom", "match_type": "keyword", "action": "block",
        "stage": "response", "patterns": ["benign"],
    })
    blocked = await guardrail.evaluate_request(
        tenant["id"], {"model": "m", "input": ["benign", "this is hate speech"]},
        model="m", request_id="emb-g2",
    )
    assert blocked["decision"] == "block"
    events2 = guardrail.query_events(tenant["id"], action="block")
    assert events2["total"] >= 1


async def test_embedding_guardrail_fail_modes_and_events_no_content(guardrail_env) -> None:
    guardrail, billing, _access, privacy_store, _plugins, _db = guardrail_env
    tenant = billing.store.default_tenant()
    guardrail.update_config({"max_scan_chars": 1000})
    policy = _policy(guardrail, tenant["id"], fail_mode="fail_closed")
    guardrail.create_rule(policy["id"], tenant["id"], {
        "name": "Hate", "category": "hate", "match_type": "builtin", "action": "block",
    })
    closed = await guardrail.evaluate_request(
        tenant["id"], {"model": "m", "input": "x" * 2000}, model="m", request_id="emb-f1"
    )
    assert closed["decision"] == "unavailable"
    assert guardrail.query_events(tenant["id"], action="block")["total"] >= 1
    guardrail.update_policy(policy["id"], tenant["id"], {"fail_mode": "fail_open"})
    opened = await guardrail.evaluate_request(
        tenant["id"], {"model": "m", "input": "x" * 2000}, model="m", request_id="emb-f2"
    )
    assert opened["decision"] == "allow"
    assert any(item.get("code") == "guardrail_input_too_large" for item in opened["warnings"])
    assert "x" * 100 not in str(guardrail.query_events(tenant["id"]))
    assert privacy_store is not None
