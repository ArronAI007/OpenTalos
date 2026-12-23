"""Policy/rule/template/config validation and CRUD (020 US1)."""

from __future__ import annotations

import pytest
from guardrail_platform.errors import GuardrailError


def _policy(name="Default", **overrides):
    data = {"name": name, "description": "desc", "stage": "both", "scope_models": ["openai/*"],
            "fail_mode": "fail_closed", "allowlist": ["OpenTalos"], "stream_buffer_chars": 256}
    data.update(overrides)
    return data


def test_policy_validation_crud_and_audit(guardrail_env) -> None:
    guardrail, billing, _access, _privacy, _plugins, _db = guardrail_env
    tenant = billing.store.default_tenant()
    policy = guardrail.create_policy(tenant["id"], _policy())
    assert policy["name"] == "Default" and policy["enabled"] is False and policy["rules"] == []
    assert guardrail.list_policies(tenant["id"])[0]["id"] == policy["id"]
    for key, value in (
        ("name", ""), ("priority", 0), ("stage", "bogus"), ("fail_mode", "bogus"),
        ("stream_buffer_chars", 32), ("scope_models", ["x" * 201]), ("allowlist", "bad"),
        ("enabled", "yes"), ("unknown", 1),
    ):
        payload = _policy(name=f"bad-{key}")
        payload[key] = value
        with pytest.raises(GuardrailError) as error:
            guardrail.create_policy(tenant["id"], payload)
        assert error.value.code == "invalid_guardrail_policy" and error.value.status_code == 400
    updated = guardrail.update_policy(policy["id"], tenant["id"], {"enabled": True, "description": "new"})
    assert updated["enabled"] is True and updated["description"] == "new"
    with pytest.raises(GuardrailError) as immutable:
        guardrail.update_policy(policy["id"], tenant["id"], {"tenant_id": "x"})
    assert immutable.value.code == "invalid_guardrail_policy"
    removed = guardrail.delete_policy(policy["id"], tenant["id"])
    assert removed["ok"] is True
    with pytest.raises(GuardrailError) as missing:
        guardrail.get_policy(policy["id"], tenant["id"])
    assert missing.value.code == "guardrail_policy_not_found"
    # audit records exist for the tenant without raw config patterns
    with billing.store._connect() as connection:
        actions = [r["action"] for r in connection.execute(
            "SELECT action FROM tenant_audit_log WHERE tenant_id = ?", (tenant["id"],)
        )]
    assert "guardrail.policy.created" in actions and "guardrail.policy.deleted" in actions


def test_rule_validation_stage_intersection_and_audit(guardrail_env) -> None:
    guardrail, billing, _access, _privacy, _plugins, _db = guardrail_env
    tenant = billing.store.default_tenant()
    policy = guardrail.create_policy(tenant["id"], _policy(stage="request"))
    rule = guardrail.create_rule(policy["id"], tenant["id"], {
        "name": "Injection", "category": "prompt_injection", "match_type": "builtin",
        "action": "block", "stage": "response",
    })
    assert rule["stage"] == "response" and rule["patterns"] == []
    bad_rules = [
        {"name": "x", "category": "bogus", "match_type": "builtin", "action": "block"},
        {"name": "x", "category": "custom", "match_type": "builtin", "action": "block"},
        {"name": "x", "category": "custom", "match_type": "regex", "action": "block", "patterns": ["("]},
        {"name": "x", "category": "prompt_injection", "match_type": "builtin", "action": "block", "display_label": "no"},
        {"name": "x", "category": "prompt_injection", "match_type": "keyword", "action": "block", "patterns": []},
        {"name": "x", "category": "hate", "match_type": "provider", "action": "redact", "threshold": 0.5},
        {"name": "x", "category": "custom", "match_type": "provider", "action": "block", "threshold": 0.5},
        {"name": "x", "category": "hate", "match_type": "builtin", "action": "block", "threshold": 0.2},
        {"name": "x", "category": "prompt_injection", "match_type": "builtin", "action": "block", "priority": 0},
    ]
    for data in bad_rules:
        with pytest.raises(GuardrailError) as error:
            guardrail.create_rule(policy["id"], tenant["id"], data)
        assert error.value.code == "invalid_guardrail_rule"
    provider_rule = guardrail.create_rule(policy["id"], tenant["id"], {
        "name": "ProviderHate", "category": "hate", "match_type": "provider",
        "action": "block", "threshold": 0.8,
    })
    assert provider_rule["threshold"] == 0.8
    updated = guardrail.update_rule(rule["id"], tenant["id"], {"action": "redact", "patterns": ["secret-term"]})
    assert updated["action"] == "redact" and updated["patterns"] == ["secret-term"]
    # audit must not record raw pattern strings
    with billing.store._connect() as connection:
        rows = connection.execute(
            "SELECT details FROM tenant_audit_log WHERE tenant_id = ? AND action LIKE 'guardrail.rule.%'",
            (tenant["id"],),
        ).fetchall()
    assert rows and all("secret-term" not in r["details"] for r in rows)
    guardrail.delete_rule(provider_rule["id"], tenant["id"])
    with pytest.raises(GuardrailError) as missing_rule:
        guardrail.update_rule(provider_rule["id"], tenant["id"], {"name": "x"})
    assert missing_rule.value.code == "guardrail_rule_not_found"


def test_template_copy_auto_apply_and_config_validation(guardrail_env) -> None:
    guardrail, billing, _access, _privacy, _plugins, _db = guardrail_env
    tenant = billing.store.default_tenant()
    template = guardrail.replace_template({
        "name": "Platform Template", "stage": "both", "fail_mode": "fail_closed",
        "stream_buffer_chars": 512,
        "rules": [
            {"name": "Hate", "category": "hate", "match_type": "builtin", "action": "block"},
            {"name": "Key", "category": "credentials", "match_type": "regex", "action": "redact",
             "patterns": ["sk-[a-z0-9]{10,}"]},
        ],
    })
    assert template["is_template"] is True and len(template["rules"]) == 2
    assert guardrail.get_template()["name"] == "Platform Template"
    # tenant policy endpoint must treat template as not found
    with pytest.raises(GuardrailError) as hidden:
        guardrail.get_policy(template["id"], tenant["id"])
    assert hidden.value.code == "guardrail_policy_not_found"
    applied = guardrail.apply_template(tenant["id"], enabled=False)
    assert applied["enabled"] is False and len(applied["rules"]) == 2 and applied["is_template"] is False
    assert all(r["policy_id"] == applied["id"] for r in applied["rules"])
    with pytest.raises(GuardrailError) as not_enabled:
        guardrail.apply_template(tenant["id"], enabled="yes")
    assert not_enabled.value.code == "invalid_guardrail_policy"
    # auto apply copies disabled policy on tenant creation
    config = guardrail.update_config({"auto_apply_platform_template": True})
    assert config["auto_apply_platform_template"] is True
    created = billing.auth.create_tenant(name="AutoGuardrailCo")
    policies = guardrail.list_policies(created["id"])
    assert len(policies) == 1 and policies[0]["enabled"] is False and len(policies[0]["rules"]) == 2
    # config validation
    for bad in (
        {"unknown": 1}, {"max_scan_chars": 50}, {"external_provider_allowed": "yes"},
        {"stream_buffer_default_chars": 2048, "stream_buffer_max_chars": 1024},
    ):
        with pytest.raises(GuardrailError) as error:
            guardrail.update_config(bad)
        assert error.value.code == "invalid_guardrail_config"
    with billing.store._connect() as connection:
        platform_actions = [r["action"] for r in connection.execute(
            "SELECT action FROM tenant_audit_log WHERE tenant_id IS NULL"
        )]
    assert "guardrail.template.updated" in platform_actions and "guardrail.config.updated" in platform_actions
    deleted = guardrail.delete_template()
    assert deleted["ok"] is True and guardrail.get_template() is None
    with pytest.raises(GuardrailError) as no_template:
        guardrail.apply_template(tenant["id"])
    assert no_template.value.code == "guardrail_template_not_found"
