"""CLI emergency operations for enterprise identity (018 US5 T049)."""

from __future__ import annotations

import json

from billing_platform.service import BillingService
from gateway_access.store import GatewayAccessStore
from identity_platform.service import IdentityService
from model_platform.control_plane import ControlPlaneStore

from apps import cli


def _seed(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db = data_dir / "chat.db"
    monkeypatch.setenv("OPENTALOS_DB_PATH", str(db))
    monkeypatch.setenv("OPENTALOS_DATA_DIR", str(data_dir))
    control = ControlPlaneStore(db)
    billing = BillingService(db, control_store=control)
    access = GatewayAccessStore(db)
    identity = IdentityService(db, billing=billing, access_store=access)
    return db, billing, access, identity


def test_cli_revoke_short_keys_and_issuer(tmp_path, monkeypatch, capsys) -> None:
    _db, billing, access, identity = _seed(tmp_path, monkeypatch)
    tenant = billing.store.default_tenant()
    issuer = identity.issuers.create_issuer(tenant["id"], {
        "name": "CLI Issuer", "max_ttl_seconds": 3600, "allowed_models": ["m"], "allowed_scopes": ["chat.read"],
    })
    key = identity.issuers.create_short_key(tenant["id"], {"name": "k1", "ttl_seconds": 600}, issuer_id=issuer["id"])
    # missing selector -> exit 2
    assert cli.main(["identity", "revoke-short-keys"]) == 2
    rc = cli.main(["identity", "revoke-short-keys", "--source", "issuer"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["revoked"] == 1 and key["id"] in payload["ids"]
    assert access.get_key(key["id"])["status"] == "revoked"
    # revoke issuer with --no-cascade keeps derived keys (new issuer/key)
    issuer2 = identity.issuers.create_issuer(tenant["id"], {
        "name": "CLI Issuer 2", "max_ttl_seconds": 3600, "allowed_models": ["m"], "allowed_scopes": ["chat.read"],
    })
    key2 = identity.issuers.create_short_key(tenant["id"], {"name": "k2", "ttl_seconds": 600}, issuer_id=issuer2["id"])
    assert cli.main(["identity", "revoke-issuer", issuer2["id"], "--no-cascade"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["revoked_keys"] == 0
    assert access.get_key(key2["id"])["status"] == "active"
    # missing issuer id -> exit 2
    assert cli.main(["identity", "revoke-issuer"]) == 2


def test_cli_disable_oidc_and_audit_export(tmp_path, monkeypatch, capsys) -> None:
    _db, billing, _access, identity = _seed(tmp_path, monkeypatch)
    tenant = billing.store.default_tenant()
    identity.oidc.update_config(tenant["id"], {
        "name": "CLI IdP", "issuer": "https://idp.test", "client_id": "opentalos",
        "client_secret": "secret-cli", "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback",
        "enabled": True,
    })
    assert cli.main(["identity", "disable-oidc"]) == 2
    assert cli.main(["identity", "disable-oidc", "--tenant-id", tenant["id"]]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["enabled"] is False
    provider = identity.store.get_provider_by_tenant(tenant["id"])
    assert provider["enabled"] in (0, False)
    csv_path = tmp_path / "audit.csv"
    assert cli.main([
        "identity", "audit-export", "--out", str(csv_path), "--format", "csv", "--tenant-id", tenant["id"],
    ]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["events"] >= 1
    content = csv_path.read_text(encoding="utf-8")
    assert content.startswith("\ufeff")
    assert "actor_type" in content and "secret-cli" not in content
    json_path = tmp_path / "audit.json"
    assert cli.main([
        "identity", "audit-export", "--out", str(json_path), "--format", "json",
        "--tenant-id", tenant["id"], "--action-filter", "oidc.config.update", "--result", "ok",
    ]) == 0
    capsys.readouterr()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["filter"]["tenant_id"] == tenant["id"]
    assert payload["events"] and all(e["action"] == "oidc.config.update" for e in payload["events"])
    assert "secret-cli" not in json_path.read_text(encoding="utf-8")
    assert cli.main(["identity", "audit-export", "--format", "csv"]) == 2
