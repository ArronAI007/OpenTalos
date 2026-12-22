"""Gateway key tenant attribution and filtering (017 US1 T012/T016)."""

from __future__ import annotations

from gateway_access.store import GatewayAccessStore
from billing_platform.auth import AuthService
from billing_platform.store import BillingStore


def test_keys_are_tenant_scoped_and_local_principal_has_billing_fields(tmp_path) -> None:
    path = tmp_path / "chat.db"
    billing = BillingStore(path)
    access = GatewayAccessStore(path)
    auth = AuthService(billing)
    tenant_a = auth.list_tenants()[0]
    tenant_b = auth.create_tenant(name="B")
    key_a = access.create_key(name="a-key", scopes=["chat.read"], tenant_id=tenant_a["id"], created_by_member_id="m1")
    key_b = access.create_key(name="b-key", scopes=["chat.read"], tenant_id=tenant_b["id"], created_by_member_id="m2")
    assert key_a["tenant_id"] == tenant_a["id"] and key_a["created_by_member_id"] == "m1"
    listed_a = access.list_keys(tenant_id=tenant_a["id"])
    assert [item["name"] for item in listed_a] == ["a-key"]
    listed_b = access.list_keys(tenant_id=tenant_b["id"])
    assert [item["name"] for item in listed_b] == ["b-key"]
    assert len(access.list_keys()) == 2
    principal = access.local_principal()
    assert principal["key_id"] == "local" and principal["member_id"] is None
    authenticated = access.authenticate(f"Bearer {key_b['key']}")
    assert authenticated["tenant_id"] == tenant_b["id"]
