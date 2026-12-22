"""OIDC provider config unit tests (018 T013)."""

from __future__ import annotations

import pytest
from billing_platform.auth import BillingError


def _cfg(mock, **overrides):
    data = {
        "name": "Corp", "issuer": mock.issuer, "client_id": mock.client_id,
        "client_secret": "TOPSECRET", "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback",
        "enabled": True,
    }
    data.update(overrides)
    return data


def test_config_secret_write_only_and_merge(identity_env) -> None:
    identity, billing, _access, mock, _db = identity_env
    tenant = billing.store.default_tenant()
    assert identity.oidc.get_config(tenant["id"])["provider"] is None
    saved = identity.oidc.update_config(tenant["id"], _cfg(mock))
    provider = saved["provider"]
    assert provider["client_secret_set"] is True and "client_secret" not in provider
    assert "TOPSECRET" not in str(saved)
    raw = identity.store.get_provider_raw(provider["id"])
    assert raw["client_secret"] == "TOPSECRET"
    # empty secret keeps existing
    kept = identity.oidc.update_config(tenant["id"], _cfg(mock, name="Corp2", client_secret=""))
    assert kept["provider"]["client_secret_set"] is True
    raw2 = identity.store.get_provider_raw(kept["provider"]["id"])
    assert raw2["client_secret"] == "TOPSECRET"
    # clear secret
    cleared = identity.oidc.update_config(tenant["id"], {
        **_cfg(mock, client_secret=""), "clear_client_secret": True,
    })
    assert cleared["provider"]["client_secret_set"] is False
    raw3 = identity.store.get_provider_raw(cleared["provider"]["id"])
    assert raw3["client_secret"] is None
    # single provider per tenant (update same id)
    assert cleared["provider"]["id"] == provider["id"]


def test_config_validation_errors_and_role_mapping(identity_env) -> None:
    identity, billing, _access, mock, _db = identity_env
    tenant = billing.store.default_tenant()
    bad_cases = [
        _cfg(mock, name=""),
        _cfg(mock, issuer="javascript:alert(1)"),
        _cfg(mock, client_id=""),
        _cfg(mock, redirect_uri="not-a-url"),
        _cfg(mock, token_auth_method="bogus"),
        _cfg(mock, token_auth_method="none", client_secret="x"),
        _cfg(mock, scopes="email"),
        _cfg(mock, default_role="admin", max_auto_role="member"),
        _cfg(mock, max_auto_role="owner"),
        _cfg(mock, role_mapping=[{"claim": "groups", "contains": "x", "role": "owner"}]),
        _cfg(mock, role_mapping=[{"claim": "groups", "role": "admin"}]),
        _cfg(mock, provisioning_mode="bogus"),
    ]
    for data in bad_cases:
        with pytest.raises(BillingError) as error:
            identity.oidc.update_config(tenant["id"], data)
        assert error.value.status_code == 400 and error.value.code == "invalid_oidc_config", data
    ok = identity.oidc.update_config(tenant["id"], _cfg(mock, role_mapping=[
        {"claim": "groups", "contains": "admins", "role": "admin"},
        {"claim": "realm.roles", "equals": "billing", "role": "billing"},
    ]))
    assert len(ok["provider"]["role_mapping"]) == 2
    audits = identity.store.query_audit(tenant["id"])
    assert any(a["action"] == "oidc.config.update" for a in audits)
    assert all("secret" not in str(a.get("details") or {}) for a in audits)
