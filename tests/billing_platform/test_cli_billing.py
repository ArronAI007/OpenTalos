"""CLI billing subcommands (017 US5 T051)."""

from __future__ import annotations

import json

from apps import cli
from billing_platform.service import BillingService
from model_platform.control_plane import ControlPlaneStore


def test_cli_billing_verify_and_close(tmp_path, capsys) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db = data_dir / "chat.db"
    billing = BillingService(db, control_store=ControlPlaneStore(db))
    tenant_id = billing.default_tenant_id()
    billing.wallet.deposit(tenant_id, amount_micros=50_000, ref_id="order-cli")
    code = cli.main(["--data-dir", str(data_dir), "billing", "verify", "--tenant-id", tenant_id, "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    code = cli.main(["--data-dir", str(data_dir), "billing", "close", "2026-12", "--json"])
    assert code == 0
    result = json.loads(capsys.readouterr().out)
    assert result["period_id"] == "2026-12" and result["ok"] is True
    assert cli.main(["--data-dir", str(data_dir), "billing", "confirm-order"]) == 2


def test_cli_billing_period_id_option(tmp_path, capsys) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db = data_dir / "chat.db"
    BillingService(db, control_store=ControlPlaneStore(db))
    code = cli.main(["--data-dir", str(data_dir), "billing", "close", "--period-id", "2026-11", "--json"])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["period_id"] == "2026-11"
