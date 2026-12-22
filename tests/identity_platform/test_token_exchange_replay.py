"""Token exchange replay, idempotency, rate limit and audit (018 US2 T024)."""

from __future__ import annotations

import time

import pytest
from billing_platform.auth import BillingError


def _setup(identity_env):
    identity, billing, _access, mock, _db = identity_env
    tenant = billing.store.default_tenant()
    identity.oidc.update_config(tenant["id"], {
        "name": "IdP", "issuer": mock.issuer, "client_id": mock.client_id,
        "client_secret": "secret", "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback",
        "enabled": True,
    })
    return identity, tenant, mock


def _token(mock, jti, sub="user-1"):
    now = int(time.time())
    return mock.sign({
        "iss": mock.issuer, "aud": mock.client_id, "sub": sub, "jti": jti,
        "iat": now, "exp": now + 300, "scope": "chat.read",
    })


def test_jti_replay_and_idempotency(identity_env) -> None:
    identity, tenant, mock = _setup(identity_env)
    token = _token(mock, "replay-jti")
    first = identity.exchange.exchange(token, {"ttl_seconds": 300}, idempotency_key="idem-1")
    assert first["duplicate"] is False and first["key"]
    # same idempotency key & same fingerprint -> duplicate metadata without plaintext
    duplicate = identity.exchange.exchange(token, {"ttl_seconds": 300}, idempotency_key="idem-1")
    assert duplicate["duplicate"] is True and duplicate["id"] == first["id"]
    assert "key" not in duplicate
    # same idempotency key different request -> conflict
    with pytest.raises(BillingError) as conflict:
        identity.exchange.exchange(token, {"ttl_seconds": 600}, idempotency_key="idem-1")
    assert conflict.value.code == "idempotency_conflict"
    # same jti without idempotency -> replay detected
    with pytest.raises(BillingError) as replay:
        identity.exchange.exchange(token, {"ttl_seconds": 300})
    assert replay.value.code == "replay_detected" and replay.value.status_code == 409
    audits = identity.store.query_audit(tenant["id"])
    assert any(a["action"] == "token_exchange.denied" for a in audits)
    assert "idem-1" not in str(next(a for a in audits if a["action"] == "token_exchange.denied").get("details"))


def test_rate_limit_per_subject(identity_env) -> None:
    identity, _tenant, mock = _setup(identity_env)
    identity.update_config({"token_exchange_max_per_minute": 1})
    first = identity.exchange.exchange(_token(mock, "rl-1"), {"ttl_seconds": 300})
    assert first["key"]
    with pytest.raises(BillingError) as limited:
        identity.exchange.exchange(_token(mock, "rl-2"), {"ttl_seconds": 300})
    assert limited.value.code == "rate_limited" and limited.value.status_code == 429
    # different subject still allowed
    other = identity.exchange.exchange(_token(mock, "rl-3", sub="user-2"), {"ttl_seconds": 300})
    assert other["key"]


def test_concurrent_idempotent_requests_do_not_duplicate(identity_env) -> None:
    import threading

    identity, _tenant, mock = _setup(identity_env)
    token = _token(mock, "concurrent-jti")
    results: list[dict] = []
    errors: list[str] = []
    lock = threading.Lock()

    def worker():
        try:
            data = identity.exchange.exchange(token, {"ttl_seconds": 300}, idempotency_key="conc-idem")
            with lock:
                results.append(data)
        except BillingError as error:
            with lock:
                errors.append(error.code or "error")
        except Exception as error:  # noqa: BLE001
            with lock:
                errors.append(type(error).__name__)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    keys = [r for r in results if not r.get("duplicate")]
    assert len(keys) <= 1
    assert len(results) + len(errors) == 4
    issued_ids = {r["id"] for r in results if r.get("id")}
    assert len(issued_ids) <= 1
