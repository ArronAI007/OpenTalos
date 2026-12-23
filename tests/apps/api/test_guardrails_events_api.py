"""Guardrail events/export/test/config API contract tests (020 US5 T031)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.guardrail_routes import create_guardrail_router


@pytest.fixture
async def events_api(guardrail_env):
    guardrail, billing, access, privacy, _plugins, _db = guardrail_env
    app = FastAPI()
    app.include_router(create_guardrail_router(guardrail, billing=billing, access_store=access))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, guardrail, billing, access, privacy


async def test_events_export_test_and_config_api(events_api) -> None:
    client, guardrail, billing, access, _privacy = events_api
    tenant = billing.store.default_tenant()
    policy = guardrail.create_policy(tenant["id"], {"name": "ApiEvents", "enabled": True})
    guardrail.create_rule(policy["id"], tenant["id"], {
        "name": "Hate", "category": "hate", "match_type": "builtin", "action": "block",
    })
    await guardrail.evaluate_request(
        tenant["id"], {"messages": [{"role": "user", "content": "hate speech"}]},
        model="openai/gpt-4o", request_id="req-api-1",
    )
    listed = await client.get("/api/guardrails/events")
    assert listed.status_code == 200, listed.text
    payload = listed.json()
    assert payload["tenant_id"] == tenant["id"] and payload["total"] >= 1
    assert payload["summary"]["by_category"].get("hate") == 1
    assert "hate speech" not in listed.text
    filtered = await client.get("/api/guardrails/events?category=hate&action=block&stage=request")
    assert filtered.status_code == 200 and filtered.json()["total"] == 1
    bad_filter = await client.get("/api/guardrails/events?category=bogus")
    assert bad_filter.status_code == 400 and "invalid_guardrail_filter" in bad_filter.text
    bad_time = await client.get("/api/guardrails/events?from=not-a-date")
    assert bad_time.status_code == 400
    csv_resp = await client.get("/api/guardrails/events/export?format=csv")
    assert csv_resp.status_code == 200
    assert csv_resp.content.startswith(b"\xef\xbb\xbf")
    header = csv_resp.content.decode("utf-8-sig").splitlines()[0]
    assert "request_id" in header and "category" in header and "result" in header
    assert "hate speech" not in csv_resp.text and "attachment" in csv_resp.headers.get("content-disposition", "").lower()
    json_resp = await client.get("/api/guardrails/events/export?format=json&action=block")
    assert json_resp.status_code == 200
    exported = json_resp.json()
    assert exported["events"] and exported["filter"]["tenant_id"] == tenant["id"]
    assert (await client.get("/api/guardrails/events/export?format=xml")).status_code == 400
    # test endpoint schema and no persistence
    before = guardrail.query_events(tenant["id"])["total"]
    test_resp = await client.post("/api/guardrails/test", json={"text": "hate speech", "stage": "request"})
    assert test_resp.status_code == 200, test_resp.text
    test_payload = test_resp.json()
    assert test_payload["decision"] == "block"
    assert test_payload["provider_used"] is False and test_payload["provider_error"] is None
    assert test_payload["redacted_preview"] and "hate speech" not in test_payload["redacted_preview"]
    assert guardrail.query_events(tenant["id"])["total"] == before
    # config API
    config = await client.get("/api/guardrails/config")
    assert config.status_code == 200
    updated = await client.put("/api/guardrails/config", json={"event_retention_days": 45})
    assert updated.status_code == 200 and updated.json()["event_retention_days"] == 45
    assert (await client.put("/api/guardrails/config", json={"max_scan_chars": 1})).status_code == 400
    # cross-tenant isolation for events/test
    other = billing.auth.create_tenant(name="OtherEvents", owner_username="e-owner", owner_password="secret1")
    other_token = billing.auth.login("e-owner", "secret1")["token"]
    other_headers = {"Authorization": f"Bearer {other_token}"}
    assert (await client.get(
        f"/api/guardrails/events?tenant_id={tenant['id']}", headers=other_headers
    )).status_code == 404
    assert (await client.post(
        "/api/guardrails/test", headers=other_headers, json={"text": "hi"}
    )).status_code == 200
    assert access and other["id"]
