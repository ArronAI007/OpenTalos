"""External identity resolution and role mapping (018 T015)."""

from __future__ import annotations

import pytest
from billing_platform.auth import BillingError
from identity_platform.identities import map_role


def _provider(identity, billing, mock, **overrides):
    identity.oidc.update_config(billing.store.default_tenant()["id"], {
        "name": "IdP", "issuer": mock.issuer, "client_id": mock.client_id,
        "client_secret": "secret", "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback",
        "enabled": True, **overrides,
    })
    return identity.store.get_provider_by_tenant(billing.store.default_tenant()["id"])


def test_map_role_mapping_caps_and_owner_forbidden() -> None:
    provider = {
        "max_auto_role": "member", "default_role": "viewer",
        "role_mapping": [
            {"claim": "groups", "contains": "admins", "role": "admin"},
            {"claim": "realm.roles", "equals": "billing", "role": "billing"},
            {"claim": "groups", "contains": "owners", "role": "owner"},
        ],
    }
    assert map_role(provider, {"groups": ["admins"]}) == "member"  # capped by max_auto_role
    assert map_role(provider, {"realm": {"roles": ["billing"]}}) == "member"  # capped
    provider["max_auto_role"] = "admin"
    assert map_role(provider, {"realm": {"roles": ["billing"]}}) == "billing"
    assert map_role(provider, {"groups": ["owners"]}) == "viewer"  # owner ignored
    assert map_role(provider, {}) == "viewer"
    assert map_role(provider, {"groups": ["admins"]}) == "admin"


def test_provisioning_modes_and_repeat_login(identity_env) -> None:
    identity, billing, _access, mock, _db = identity_env
    tenant = billing.store.default_tenant()
    provider = _provider(identity, billing, mock, provisioning_mode="auto_create")
    claims = {"sub": "sub-1", "email": "alice@corp.test", "preferred_username": "alice", "groups": []}
    external, member, role = identity.resolver.resolve(provider, claims)
    assert role == "viewer" and member["role"] == "viewer"
    assert external["subject"] == "sub-1" and external["member_id"] == member["id"]
    again, same_member, _ = identity.resolver.resolve(provider, claims)
    assert again["id"] == external["id"] and same_member["id"] == member["id"]
    assert len(billing.auth.list_members(tenant["id"])) == 1
    hidden = identity.resolver.list_identities(tenant["id"])[0]
    assert hidden["email"] == "al***@corp.test"
    # bind_only requires matching existing active member by username
    provider_bind = _provider(identity, billing, mock, provisioning_mode="bind_only")
    with pytest.raises(BillingError) as missing:
        identity.resolver.resolve(provider_bind, {"sub": "sub-2", "preferred_username": "nobody"})
    assert missing.value.status_code == 403 and missing.value.code == "identity_not_bound"
    billing.auth.create_member(
        billing.auth.local_principal(), username="carol", password="secret1", role="member"
    )
    bound, carol, _ = identity.resolver.resolve(provider_bind, {"sub": "sub-3", "preferred_username": "carol"})
    assert carol["username"] == "carol" and bound["subject"] == "sub-3"
    # bind_only does not change existing member role
    assert carol["role"] == "member"
    # reject mode denies unprovisioned users
    provider_reject = _provider(identity, billing, mock, provisioning_mode="reject")
    with pytest.raises(BillingError) as rejected:
        identity.resolver.resolve(provider_reject, {"sub": "sub-4", "preferred_username": "dave"})
    assert rejected.value.status_code == 403 and rejected.value.code == "identity_not_bound"
    audits = identity.store.query_audit(tenant["id"])
    assert any(a["action"] == "login.denied" and a["reason"] == "provisioning_rejected" for a in audits)
    assert any(a["action"] == "oidc.bind" for a in audits)


def test_manual_bind_unbind_conflicts(identity_env) -> None:
    identity, billing, _access, mock, _db = identity_env
    tenant = billing.store.default_tenant()
    _provider(identity, billing, mock)
    member = billing.auth.create_member(
        billing.auth.local_principal(), username="bind-user", password="secret1", role="member"
    )
    bound = identity.resolver.bind(tenant["id"], member_id=member["id"], subject="manual-sub", email="b@corp.test")
    assert bound["subject"] == "manual-sub"
    with pytest.raises(BillingError) as conflict:
        identity.resolver.bind(tenant["id"], member_id=member["id"], subject="manual-sub")
    assert conflict.value.status_code == 409
    with pytest.raises(BillingError) as missing:
        identity.resolver.bind(tenant["id"], member_id="missing", subject="x")
    assert missing.value.status_code == 404
    identity.resolver.unbind(tenant["id"], bound["id"])
    with pytest.raises(BillingError):
        identity.resolver.unbind(tenant["id"], bound["id"])
