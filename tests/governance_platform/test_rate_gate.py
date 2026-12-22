"""RPM/TPM sliding windows, concurrency and Retry-After (019 US3)."""

from __future__ import annotations

import datetime
import threading

import pytest
from governance_platform.errors import GovernanceError
from governance_platform.gate import candidate_allowed, model_allowed


class Resolved:
    def __init__(self, model_id="gpt-4o", provider="openai", account_name="Primary"):
        self.model_id = model_id
        self.provider = provider
        self.account_name = account_name


def _setup(governance_env, **plan_overrides):
    governance, billing, access, _db = governance_env
    tenant = billing.store.default_tenant()
    data = {"code": "rate", "name": "Rate", **plan_overrides}
    plan = governance.create_plan(data)
    governance.assign_plan(tenant["id"], plan["id"])
    key = access.create_key(name="rate-key", scopes=["chat.read"], tenant_id=tenant["id"])
    principal = access.authenticate(f"Bearer {key['key']}")
    return governance, billing, access, tenant, principal


def _complete(governance, principal, request_id, model="gpt-4o"):
    result = governance.gate.admit(principal, model, request_id=request_id)
    governance.gate.mark_started(result["lease"]["id"])
    return result["lease"]


def test_rpm_window_and_retry_after(governance_env) -> None:
    governance, _billing, _access, _tenant, principal = _setup(governance_env, rpm=2)
    now = [datetime.datetime(2026, 4, 1, 12, 0, 0, tzinfo=datetime.UTC)]
    governance.store.clock = lambda: now[0]
    _complete(governance, principal, "r1")
    _complete(governance, principal, "r2")
    with pytest.raises(GovernanceError) as blocked:
        governance.gate.admit(principal, "gpt-4o", request_id="r3")
    assert blocked.value.code == "rate_limit_exceeded" and blocked.value.limit_type == "rpm"
    assert blocked.value.status_code == 429
    assert blocked.value.retry_after == 60
    assert blocked.value.headers["X-RateLimit-Limit"] == "2"
    assert blocked.value.headers["X-RateLimit-Remaining"] == "0"
    assert blocked.value.headers["Retry-After"] == "60"
    now[0] = now[0] + datetime.timedelta(seconds=60)
    assert governance.gate.admit(principal, "gpt-4o", request_id="r4")["lease"]["status"] == "pending"


def test_tpm_window_uses_settled_tokens(governance_env) -> None:
    governance, _billing, _access, _tenant, principal = _setup(governance_env, tpm=100)
    now = [datetime.datetime(2026, 4, 1, 12, 0, 0, tzinfo=datetime.UTC)]
    governance.store.clock = lambda: now[0]
    lease = _complete(governance, principal, "t1")
    governance.gate.settle_lease("t1", input_tokens=60, output_tokens=40, cost_micros=10)
    with pytest.raises(GovernanceError) as blocked:
        governance.gate.admit(principal, "gpt-4o", request_id="t2")
    assert blocked.value.code == "rate_limit_exceeded" and blocked.value.limit_type == "tpm"
    assert blocked.value.retry_after == 60
    assert blocked.value.headers["X-RateLimit-Limit"] == "100"
    now[0] = now[0] + datetime.timedelta(seconds=61)
    assert governance.gate.admit(principal, "gpt-4o", request_id="t3")["lease"]["id"] != lease["id"]


def test_key_rate_limits_and_model_override(governance_env) -> None:
    governance, _billing, access, tenant, _principal = _setup(
        governance_env, rpm=100, model_rate_limits=[{"model_pattern": "openai/gpt-4o", "rpm": 1}]
    )
    plan = governance.store.current_plan(tenant["id"])[0]
    # model override applies to matching requested model
    _complete(governance, _principal, "m1", model="openai/gpt-4o")
    with pytest.raises(GovernanceError) as override:
        governance.gate.admit(_principal, "openai/gpt-4o", request_id="m2")
    assert override.value.limit_type == "rpm"
    # different model is still allowed
    assert governance.gate.admit(_principal, "openai/gpt-4o-mini", request_id="m3")["lease"]
    # key-level rpm limit without plan override
    governance.update_plan(plan["id"], {"model_rate_limits": []})
    key = access.create_key(name="key-rpm", scopes=["chat.read"], tenant_id=tenant["id"], rpm=1)
    key_principal = access.authenticate(f"Bearer {key['key']}")
    _complete(governance, key_principal, "k1", model="m")
    with pytest.raises(GovernanceError) as key_blocked:
        governance.gate.admit(key_principal, "m", request_id="k2")
    assert key_blocked.value.code == "rate_limit_exceeded" and key_blocked.value.limit_type == "rpm"
    assert key_blocked.value.headers["X-RateLimit-Limit"] == "1"
    # key tpm
    key_tpm = access.create_key(name="key-tpm", scopes=["chat.read"], tenant_id=tenant["id"], tpm=50)
    tpm_principal = access.authenticate(f"Bearer {key_tpm['key']}")
    _complete(governance, tpm_principal, "kt1")
    governance.gate.settle_lease("kt1", input_tokens=50, output_tokens=0, cost_micros=1)
    with pytest.raises(GovernanceError) as tpm_blocked:
        governance.gate.admit(tpm_principal, "m", request_id="kt2")
    assert tpm_blocked.value.code == "rate_limit_exceeded" and tpm_blocked.value.limit_type == "tpm"


def test_concurrency_release_stale_and_parallel_last_slot(governance_env) -> None:
    governance, _billing, _access, _tenant, principal = _setup(governance_env, max_concurrency=1)
    first = governance.gate.admit(principal, "m", request_id="c1")["lease"]
    with pytest.raises(GovernanceError) as blocked:
        governance.gate.admit(principal, "m", request_id="c2")
    assert blocked.value.code == "concurrency_limit_exceeded"
    assert blocked.value.status_code == 429 and blocked.value.retry_after == 1
    assert blocked.value.limit_type == "max_concurrency"
    governance.gate.finish(first["id"])
    assert governance.gate.admit(principal, "m", request_id="c3")["lease"]["id"]
    # parallel thread contention
    results: list[bool] = []
    errors: list[str] = []
    lock = threading.Lock()

    def worker(index: int) -> None:
        try:
            governance.gate.admit(principal, "m", request_id=f"thread-{index}")
            with lock:
                results.append(True)
        except GovernanceError as error:
            with lock:
                errors.append(error.code or "error")

    # release any existing lease first by advancing stale clock
    now = datetime.datetime.now(datetime.UTC)
    governance.store.clock = lambda: now + datetime.timedelta(seconds=1000)
    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 1 and len(errors) == 3
    assert all(code == "concurrency_limit_exceeded" for code in errors)


def test_entitlement_helpers() -> None:
    assert model_allowed([], "anything")
    assert model_allowed(["openai/*"], "openai/gpt-4o")
    assert not model_allowed(["openai/*"], "anthropic/claude")
    resolved = Resolved()
    assert candidate_allowed([], resolved)
    assert candidate_allowed(["openai/gpt-4o"], resolved)
    assert candidate_allowed(["openai/Primary/gpt-4o"], resolved)
    assert not candidate_allowed(["anthropic/*"], resolved)
