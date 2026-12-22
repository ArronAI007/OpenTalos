"""Audit helper extension columns and compatibility (018 T008)."""

from __future__ import annotations

import datetime


def test_audit_extended_fields_and_query_filters(identity_env) -> None:
    identity, billing, _access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    identity.audit(
        tenant["id"], "issuer.created", actor_type="member", actor_label="alice",
        target_type="issuer", target_id="iss-1", result="ok", reason="created",
        client_ip="127.0.0.1", details={"name": "ci"},
    )
    identity.audit(tenant["id"], "token_exchange.denied", actor_type="oidc",
                   result="denied", reason="replay_detected", details={"jti": "x"})
    identity.audit(tenant["id"], "member.login", actor_type="member",
                   result="failed", reason="bad password", details={"username": "bob"})
    # old 017-style call remains compatible
    billing.store.audit(tenant["id"], None, "member.login", {"username": "alice"})
    events = identity.store.query_audit(tenant["id"])
    created = next(e for e in events if e["action"] == "issuer.created")
    assert created["actor_type"] == "member" and created["actor_label"] == "alice"
    assert created["target_type"] == "issuer" and created["target_id"] == "iss-1"
    assert created["result"] == "ok" and created["reason"] == "created"
    assert created["client_ip"] == "127.0.0.1"
    # filters
    denied = identity.store.query_audit(tenant["id"], action="token_exchange.denied", result="denied")
    assert len(denied) == 1 and denied[0]["reason"] == "replay_detected"
    by_actor = identity.store.query_audit(tenant["id"], actor_type="oidc")
    assert len(by_actor) == 1
    limited = identity.store.query_audit(tenant["id"], limit=2)
    assert len(limited) == 2
    future = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)).isoformat()
    assert identity.store.query_audit(tenant["id"], date_from=future) == []
    past = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)).isoformat()
    assert len(identity.store.query_audit(tenant["id"], date_from=past, date_to=future)) >= 4
    assert len(identity.store.query_audit(tenant["id"], date_to=past)) == 0
