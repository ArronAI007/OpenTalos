"""AuthService multiple tenant-created hooks (020 T007)."""

from __future__ import annotations

from billing_platform.service import BillingService


def test_multi_tenant_hooks_preserve_single_hook(tmp_path) -> None:
    billing = BillingService(tmp_path / "hooks.db")
    calls: list[tuple[str, str]] = []
    billing.auth.tenant_created_hook = lambda tenant_id, actor: calls.append(("single", tenant_id))
    billing.auth.tenant_created_hooks.append(lambda tenant_id, actor: calls.append(("multi1", tenant_id)))
    billing.auth.tenant_created_hooks.append(lambda tenant_id, actor: calls.append(("multi2", tenant_id)))
    tenant = billing.auth.create_tenant(name="HookCo")
    assert [c[0] for c in calls] == ["single", "multi1", "multi2"]
    assert all(c[1] == tenant["id"] for c in calls)
