"""Guardrail policy/rule/template/config API contract tests (020 US1 T010)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.guardrail_routes import create_guardrail_router


@pytest.fixture
async def guardrail_api(guardrail_env):
    guardrail, billing, access, privacy, _plugins, _db = guardrail_env
    app = FastAPI()
    app.include_router(create_guardrail_router(guardrail, billing=billing, access_store=access))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, guardrail, billing, access, privacy


async def test_policy_rule_template_config_api_contract(guardrail_api) -> None:
    client, _guardrail, billing, _access, _privacy = guardrail_api
    tenant = billing.store.default_tenant()
    created = await client.post("/api/guardrails/policies", json={
        "name": "HateGuard", "stage": "request", "fail_mode": "fail_closed",
        "scope_models": ["openai/*"], "allowlist": ["OpenTalos"], "stream_buffer_chars": 256,
        "enabled": True,
    })
    assert created.status_code == 201, created.text
    policy = created.json()
    assert policy["name"] == "HateGuard" and policy["rules"] == []
    bad = await client.post("/api/guardrails/policies", json={"name": ""})
    assert bad.status_code == 400 and "invalid_guardrail_policy" in bad.text
    unknown = await client.post("/api/guardrails/policies", json={"name": "X", "bogus": 1})
    assert unknown.status_code == 400 and "invalid_guardrail_policy" in unknown.text
    listed = await client.get("/api/guardrails/policies")
    assert listed.status_code == 200 and listed.json()["tenant_id"] == tenant["id"]
    assert listed.json()["policies"][0]["id"] == policy["id"]
    got = await client.get(f"/api/guardrails/policies/{policy['id']}")
    assert got.status_code == 200
    patched = await client.patch(f"/api/guardrails/policies/{policy['id']}", json={"description": "updated"})
    assert patched.status_code == 200 and patched.json()["description"] == "updated"
    missing = await client.get("/api/guardrails/policies/not-found")
    assert missing.status_code == 404 and "guardrail_policy_not_found" in missing.text
    # rules
    rule_resp = await client.post(f"/api/guardrails/policies/{policy['id']}/rules", json={
        "name": "Hate", "category": "hate", "match_type": "builtin", "action": "block",
        "stage": "response",
    })
    assert rule_resp.status_code == 201, rule_resp.text
    rule = rule_resp.json()
    assert rule["stage"] == "response" and rule["patterns"] == []
    bad_rule = await client.post(f"/api/guardrails/policies/{policy['id']}/rules", json={
        "name": "Bad", "category": "custom", "match_type": "regex", "action": "block", "patterns": ["("],
    })
    assert bad_rule.status_code == 400 and "invalid_guardrail_rule" in bad_rule.text
    updated_rule = await client.patch(f"/api/guardrails/rules/{rule['id']}", json={"action": "warn"})
    assert updated_rule.status_code == 200 and updated_rule.json()["action"] == "warn"
    deleted_rule = await client.delete(f"/api/guardrails/rules/{rule['id']}")
    assert deleted_rule.status_code == 200
    assert (await client.delete(f"/api/guardrails/rules/{rule['id']}")).status_code == 404
    # template platform flow
    template = await client.put("/api/guardrails/template", json={
        "name": "Platform Template", "stage": "both", "fail_mode": "fail_closed",
        "rules": [{"name": "Key", "category": "credentials", "match_type": "builtin", "action": "redact"}],
    })
    assert template.status_code == 200, template.text
    template_id = template.json()["template"]["id"]
    assert template.json()["template"]["is_template"] is True
    # template hidden from tenant policy endpoint
    hidden = await client.get(f"/api/guardrails/policies/{template_id}")
    assert hidden.status_code == 404 and "guardrail_policy_not_found" in hidden.text
    got_template = await client.get("/api/guardrails/template")
    assert got_template.status_code == 200 and got_template.json()["template"]["name"] == "Platform Template"
    applied = await client.post(f"/api/guardrails/tenants/{tenant['id']}/apply-template", json={"enabled": False})
    assert applied.status_code == 201, applied.text
    assert applied.json()["enabled"] is False and len(applied.json()["rules"]) == 1
    # config
    config = await client.get("/api/guardrails/config")
    assert config.status_code == 200 and config.json()["stream_buffer_default_chars"] == 512
    bad_config = await client.put("/api/guardrails/config", json={"max_scan_chars": 10})
    assert bad_config.status_code == 400 and "invalid_guardrail_config" in bad_config.text
    good_config = await client.put("/api/guardrails/config", json={"event_retention_days": 30})
    assert good_config.status_code == 200 and good_config.json()["event_retention_days"] == 30
    deleted_template = await client.delete("/api/guardrails/template")
    assert deleted_template.status_code == 200
    assert (await client.get("/api/guardrails/template")).json()["template"] is None
    deleted_policy = await client.delete(f"/api/guardrails/policies/{policy['id']}")
    assert deleted_policy.status_code == 200
