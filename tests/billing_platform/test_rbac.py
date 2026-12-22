"""Role permission matrix, cross-tenant isolation and audit (017 US1 T011/T015)."""

from __future__ import annotations

import pytest

from billing_platform.auth import ALL_PERMISSIONS, PERMISSIONS, BillingError, has_permission


def test_permission_matrix_matches_contract() -> None:
    assert PERMISSIONS["viewer"] == {"billing.read", "usage.read"}
    assert "gateway_keys.own" in PERMISSIONS["member"] and "recharge.create" in PERMISSIONS["member"]
    assert "billing.manage" in PERMISSIONS["billing"]
    assert "pricing.manage" in PERMISSIONS["admin"]
    assert "platform.manage" not in PERMISSIONS["admin"]
    assert PERMISSIONS["owner"] == set(ALL_PERMISSIONS)
    assert has_permission("viewer", "billing.manage") is False
    assert has_permission("admin", "members.manage") is True


def test_cross_tenant_isolation_and_audit(service) -> None:
    tenant_a, owner_a = service.auth.create_tenant(name="A", owner_username="alice", owner_password="secret1"), None
    tenant_b, owner_b = service.auth.create_tenant(name="B", owner_username="bob", owner_password="secret1"), None
    principal_a = service.auth.authenticate_token(service.auth.login("alice", "secret1")["token"])
    principal_b = service.auth.authenticate_token(service.auth.login("bob", "secret1")["token"])
    assert principal_a["tenant_id"] == tenant_a["id"]
    # other tenant cannot update A
    with pytest.raises(BillingError) as denied:
        service.auth.update_tenant(principal_b, tenant_a["id"], name="hacked")
    assert denied.value.status_code in (403, 404)
    # cannot create member into another tenant without platform permission
    with pytest.raises(BillingError) as denied_member:
        service.auth.create_member(
            principal_b, username="eve", password="secret3", role="member", tenant_id=tenant_a["id"]
        )
    assert denied_member.value.status_code == 403
    # non-owner cannot grant owner
    admin = service.auth.create_member(principal_a, username="aadmin", password="secret2", role="admin")
    principal_admin = service.auth.authenticate_token(service.auth.login("aadmin", "secret2")["token"])
    with pytest.raises(BillingError) as denied_owner:
        service.auth.update_member(principal_admin, admin["id"], role="owner")
    assert denied_owner.value.status_code == 403
    # audit entries recorded for creates/updates and tenant scoped
    audits_a = service.auth.list_audit(tenant_a["id"])
    audits_b = service.auth.list_audit(tenant_b["id"])
    assert any(item["action"] == "member.create" for item in audits_a)
    assert all(item["tenant_id"] == tenant_b["id"] for item in audits_b)
