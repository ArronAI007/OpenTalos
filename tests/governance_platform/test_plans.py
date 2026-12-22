"""Plan validation, CRUD, defaults, archive and assignment (019 US1)."""

from __future__ import annotations

import pytest
from governance_platform.errors import GovernanceError


def _plan(**overrides):
    data = {
        "code": "pro", "name": "Pro", "description": "Pro plan",
        "allowed_models": ["openai/*"], "monthly_requests": 1000,
        "monthly_tokens": 100000, "monthly_cost_micros": 5000000,
        "rpm": 60, "tpm": 10000, "max_concurrency": 5,
        "model_rate_limits": [{"model_pattern": "openai/gpt-4o", "rpm": 10}],
        "overage_mode": "wallet",
    }
    data.update(overrides)
    return data


def test_plan_validation_and_crud(governance_env) -> None:
    governance, billing, _access, _db = governance_env
    billing.store.default_tenant()
    plan = governance.create_plan(_plan())
    assert plan["code"] == "pro" and plan["is_default"] is False
    assert plan["allowed_models"] == ["openai/*"] and plan["rpm"] == 60
    assert plan["status"] == "active" and plan["archived_at"] is None
    listed = governance.list_plans()
    assert [p["code"] for p in listed] == ["pro"]
    # duplicate code
    with pytest.raises(GovernanceError) as error:
        governance.create_plan(_plan())
    assert error.value.code == "plan_code_conflict" and error.value.status_code == 409
    # invalid payloads
    bad_cases = [
        {"code": "Bad Code"},
        {"name": ""},
        {"description": "x" * 301},
        {"allowed_models": [""]},
        {"monthly_requests": -1},
        {"monthly_tokens": True},
        {"rpm": 0},
        {"model_rate_limits": [{"model_pattern": "m"}]},
        {"model_rate_limits": [{"model_pattern": "m", "rpm": 5}, {"model_pattern": "m", "tpm": 5}]},
        {"model_rate_limits": [{"model_pattern": "m", "rpm": 5, "extra": 1}]},
        {"overage_mode": "bogus"},
    ]
    for index, override in enumerate(bad_cases):
        payload = _plan(code=f"bad{index}")
        payload.update(override)
        with pytest.raises(GovernanceError) as invalid:
            governance.create_plan(payload)
        assert invalid.value.code == "invalid_plan" and invalid.value.status_code == 400
    # partial update + immutable fields
    updated = governance.update_plan(plan["id"], {"name": "Pro 2", "monthly_requests": None, "rpm": None})
    assert updated["name"] == "Pro 2" and updated["monthly_requests"] is None and updated["rpm"] is None
    with pytest.raises(GovernanceError) as immutable:
        governance.update_plan(plan["id"], {"code": "other"})
    assert immutable.value.code == "invalid_plan"
    assert governance.get_plan("missing") if False else True
    with pytest.raises(GovernanceError) as missing:
        governance.get_plan("missing")
    assert missing.value.code == "plan_not_found" and missing.value.status_code == 404
    events = governance.audit(action="plan.created")
    assert events and events[0]["details"]["code"] == "pro"


def test_default_plan_uniqueness_and_archive(governance_env) -> None:
    governance, billing, _access, _db = governance_env
    first = governance.create_plan(_plan(code="free", name="Free", is_default=True))
    second = governance.create_plan(_plan(code="pro", name="Pro"))
    assert governance.get_plan(first["id"])["is_default"] is True
    updated = governance.update_plan(second["id"], {"is_default": True})
    assert updated["is_default"] is True
    assert governance.get_plan(first["id"])["is_default"] is False
    # default plan cannot be archived
    with pytest.raises(GovernanceError) as is_default:
        governance.archive_plan(second["id"])
    assert is_default.value.code == "plan_is_default" and is_default.value.status_code == 409
    # archived plan is read-only, idempotent archive duplicate, not assignable
    archived = governance.archive_plan(first["id"])
    assert archived["status"] == "archived" and archived["archived_at"]
    again = governance.archive_plan(first["id"])
    assert again["duplicate"] is True
    with pytest.raises(GovernanceError) as read_only:
        governance.update_plan(first["id"], {"name": "Nope"})
    assert read_only.value.code == "plan_archived" and read_only.value.status_code == 409
    tenant = billing.store.default_tenant()
    with pytest.raises(GovernanceError) as not_assignable:
        governance.assign_plan(tenant["id"], first["id"])
    assert not_assignable.value.code == "plan_not_assignable" and not_assignable.value.status_code == 409
    # creating a new default clears old
    third = governance.create_plan(_plan(code="enterprise", name="Enterprise", is_default=True))
    assert governance.get_plan(second["id"])["is_default"] is False
    assert governance.get_plan(third["id"])["is_default"] is True
    events = governance.audit(action="plan.default_changed")
    assert len(events) >= 2


def test_assignment_switch_unassign_history_and_default_hook(governance_env) -> None:
    governance, billing, _access, _db = governance_env
    tenant = billing.store.default_tenant()
    free = governance.create_plan(_plan(code="free", name="Free", is_default=True))
    pro = governance.create_plan(_plan(code="pro", name="Pro"))
    # default plan auto-assigns newly created tenants
    created = billing.auth.create_tenant(name="AutoPlanCo")
    current = governance.current_plan(created["id"])
    assert current["plan"]["id"] == free["id"] and current["legacy"] is False
    events = governance.audit(tenant_id=created["id"], action="plan.assigned")
    assert events and events[0]["details"]["auto"] is True
    # assign to default tenant, idempotent same plan, switch, history
    assigned = governance.assign_plan(tenant["id"], pro["id"], {"actor_type": "member", "member_id": "m1", "actor_label": "alice"}, reason="upgrade")
    assert assigned["plan"]["id"] == pro["id"] and assigned["duplicate"] is False
    duplicate = governance.assign_plan(tenant["id"], pro["id"], reason="again")
    assert duplicate["duplicate"] is True
    history = governance.plan_history(tenant["id"])
    assert len(history["assignments"]) == 1 and history["assignments"][0]["effective_to"] is None
    switched = governance.assign_plan(tenant["id"], free["id"], reason="downgrade")
    assert switched["plan"]["id"] == free["id"]
    history = governance.plan_history(tenant["id"])
    assert len(history["assignments"]) == 2
    assert history["assignments"][0]["effective_to"] is None
    assert history["assignments"][1]["effective_to"] is not None
    # unassign -> legacy, idempotent
    removed = governance.assign_plan(tenant["id"], None, reason="emergency")
    assert removed["plan"] is None and removed["legacy"] is True and removed["duplicate"] is False
    again = governance.assign_plan(tenant["id"], None)
    assert again["duplicate"] is True
    assert governance.current_plan(tenant["id"])["legacy"] is True
    with pytest.raises(GovernanceError) as missing_tenant:
        governance.assign_plan("missing-tenant", pro["id"])
    assert missing_tenant.value.code == "tenant_not_found" and missing_tenant.value.status_code == 404
    with pytest.raises(GovernanceError) as long_reason:
        governance.assign_plan(tenant["id"], pro["id"], reason="x" * 201)
    assert long_reason.value.code == "invalid_plan"
