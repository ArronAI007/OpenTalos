"""Usage API embedding filter/CSV/admin auth tests (021 T034)."""

from __future__ import annotations

import httpx
import pytest
from billing_platform.service import BillingService
from fastapi import FastAPI
from gateway.request_log import GatewayRequestLog
from gateway_access.store import GatewayAccessStore
from model_platform.control_plane import ControlPlaneStore

from apps.api.model_control import create_model_control_router


@pytest.fixture
async def usage_api(tmp_path):
    db = tmp_path / "usage.db"
    store = ControlPlaneStore(db)
    billing = BillingService(db, control_store=store)
    access = GatewayAccessStore(db)
    log = GatewayRequestLog(db)
    for rid, protocol, tenant, key in (
        ("u1", "openai-embeddings", "t1", "k1"),
        ("u2", "openai-chat", "t1", "k1"),
    ):
        log.start(model_requested="m", stream=False, client="127.0.0.1", client_name="api",
                 request_id=rid, protocol=protocol, tenant_id=tenant, key_id=key)
        log.finish(rid, status="ok", model_resolved="m", provider="openai", account_name="Primary",
                   input_tokens=4, output_tokens=0, cost_usd=0.00001,
                   usage_estimated=protocol == "openai-embeddings")
    app = FastAPI()
    app.include_router(create_model_control_router(store, billing=billing, access_store=access))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, billing, log


async def test_usage_api_protocol_tenant_key_filters_csv_and_admin_auth(usage_api) -> None:
    client, billing, _log = usage_api
    page = await client.get("/api/model-control/usage/requests?protocol=openai-embeddings&tenant_id=t1&key_id=k1")
    assert page.status_code == 200, page.text
    assert page.json()["total"] == 1
    assert page.json()["requests"][0]["id"] == "u1"
    assert page.json()["requests"][0]["usage_estimated"] is True
    report = await client.get("/api/model-control/usage/report?protocol=openai-embeddings&tenant_id=t1")
    assert report.status_code == 200 and report.json()["summary"]["requests"] == 1
    csv_resp = await client.get("/api/model-control/usage.csv?protocol=openai-embeddings&tenant_id=t1")
    assert csv_resp.status_code == 200
    header = csv_resp.text.splitlines()[0]
    for column in ("protocol", "usage_estimated", "tenant_id", "key_id"):
        assert column in header
    assert "u1" in csv_resp.text and "u2" not in csv_resp.text
    # non-platform tenant member is denied and audited
    billing.auth.create_tenant(name="Other", owner_username="owner", owner_password="secret1")
    token = billing.auth.login("owner", "secret1")["token"]
    denied = await client.get(
        "/api/model-control/usage/requests?tenant_id=t1",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert denied.status_code == 403
    with billing.store._connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM tenant_audit_log WHERE action = 'admin.denied'"
        ).fetchone()[0] >= 1
