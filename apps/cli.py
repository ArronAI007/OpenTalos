"""Small automation CLI: quota, settings, and Agent profiles.

Run from the repository (`python -m apps.cli ...`) or from a packaged runtime.
It reads the same SQLite database as the desktop app.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "packages") not in sys.path:
    sys.path.insert(0, str(ROOT / "packages"))

from agent_platform.store import AgentPlatformStore  # noqa: E402
from apps.runtime_paths import user_data_dir  # noqa: E402
from model_platform.app_settings import AppSettingsStore  # noqa: E402
from model_platform.control_plane import (  # noqa: E402
    ControlPlaneStore,
    ControlPlaneValidationError,
)


def _database(args: argparse.Namespace) -> Path:
    data = Path(args.data_dir).expanduser() if args.data_dir else user_data_dir()
    return data / "chat.db"


def _parse_value(raw: str):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def command_quota(args: argparse.Namespace) -> int:
    store = ControlPlaneStore(_database(args))
    accounts = {item["id"]: item for item in store.list_accounts()}
    rows = []
    for snapshot in store.latest_quota_snapshots():
        account = accounts.get(snapshot["account_id"], {})
        rows.append(
            {
                "account": account.get("name") or snapshot["account_id"],
                "provider": account.get("provider"),
                "window": snapshot["window_name"],
                "remaining": snapshot["remaining"],
                "limit": snapshot["limit_value"],
                "unit": snapshot["unit"],
                "reset_at": snapshot.get("reset_at"),
                "read_at": snapshot.get("read_at"),
            }
        )
    if args.json:
        print(json.dumps({"quota": rows}, ensure_ascii=False, indent=2))
        return 0
    if not rows:
        print("no quota snapshots")
        return 0
    for row in rows:
        limit = f"/{row['limit']}" if row["limit"] else ""
        print(
            f"{row['provider'] or '-'} {row['account']} {row['window']}: "
            f"{row['remaining']}{limit} {row['unit']} (reset {row['reset_at'] or '-'})"
        )
    return 0


def command_settings(args: argparse.Namespace) -> int:
    settings = AppSettingsStore(ControlPlaneStore(_database(args)))
    if args.action == "list":
        current = settings.get()
        if args.json:
            print(json.dumps(current, ensure_ascii=False, indent=2))
        else:
            for key in sorted(current):
                print(f"{key}={json.dumps(current[key], ensure_ascii=False)}")
        return 0
    if args.action == "get":
        value = settings.get().get(args.key)
        if value is None:
            print(f"unknown setting: {args.key}", file=sys.stderr)
            return 2
        print(json.dumps(value, ensure_ascii=False) if args.json else value)
        return 0
    if args.action == "set":
        try:
            updated = settings.update({args.key: _parse_value(args.value)})
        except ControlPlaneValidationError as error:
            print(f"invalid setting: {error}", file=sys.stderr)
            return 2
        print(f"{args.key}={json.dumps(updated.get(args.key), ensure_ascii=False)}")
        return 0
    return 2


def command_profile(args: argparse.Namespace) -> int:
    store = AgentPlatformStore(_database(args))
    if args.action == "list":
        rows = store.list_profiles()
        if args.json:
            print(json.dumps({"profiles": rows}, ensure_ascii=False, indent=2))
        else:
            for row in rows:
                print(f"{row['name']} ({len(row['payload'].get('bindings', {}))} agents)")
        return 0
    if args.action == "save":
        row = store.save_profile(args.name)
        print(f"saved profile {row['name']}")
        return 0
    if args.action == "use":
        bindings = store.apply_profile(args.name)
        print(f"applied profile {args.name} to {len(bindings)} agents")
        return 0
    return 2


def command_service(args: argparse.Namespace) -> int:
    from release_platform import service_manager

    data_dir = Path(args.data_dir).expanduser() if args.data_dir else user_data_dir()
    action = args.action
    try:
        if action == "install":
            result = service_manager.install(data_dir=data_dir)
        elif action == "uninstall":
            result = service_manager.uninstall()
        elif action == "start":
            result = service_manager.start()
        elif action == "stop":
            result = service_manager.stop()
        else:
            result = service_manager.status()
            if args.json:
                print(json.dumps(result, ensure_ascii=False))
            else:
                print(
                    f"service={result.get('service_name')} available={result.get('available')}"
                    f" installed={result.get('installed')} running={result.get('running')}"
                )
            if not result.get("available"):
                print(result.get("last_error") or "service unavailable", file=sys.stderr)
                return 1
            if not result.get("installed"):
                return 1
            return 0 if result.get("running") else 3
    except service_manager.ServiceManagerError as error:
        print(f"service {action} failed: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    elif result.get("ok"):
        print(f"service {action} ok: {result.get('service_name')}")
    else:
        print(f"service {action} failed: {result.get('error')}", file=sys.stderr)
    return 0 if result.get("ok") else 1


def command_billing(args: argparse.Namespace) -> int:
    from billing_platform.service import BillingService

    database = _database(args)
    control_store = ControlPlaneStore(database)
    billing = BillingService(database, control_store=control_store)
    action = args.action
    try:
        if action == "close":
            result = billing.invoices.close_period(args.period or getattr(args, "period_id", None))
        elif action == "verify":
            tenant = args.tenant_id or billing.default_tenant_id()
            result = billing.wallet.verify_ledger(tenant)
        elif action == "confirm-order":
            if not args.tenant_id or not args.order_id or not args.txn:
                print("confirm-order requires --tenant-id, --order-id and --txn", file=sys.stderr)
                return 2
            result = billing.payments.confirm_order(
                args.tenant_id, args.order_id, external_txn_id=args.txn,
                amount_micros=args.amount_micros,
            )
        elif action == "reconcile":
            if not args.channel or not args.file or not args.period_start or not args.period_end:
                print("reconcile requires --channel, --file, --period-start and --period-end", file=sys.stderr)
                return 2
            import csv as _csv

            tenant = args.tenant_id or billing.default_tenant_id()
            with open(args.file, "r", encoding="utf-8-sig") as handle:
                rows = [
                    {
                        "transaction_id": row.get("transaction_id") or row.get("external_txn_id") or "",
                        "amount_micros": int(row.get("amount_micros") or 0),
                    }
                    for row in _csv.DictReader(handle)
                ]
            result = billing.payments.reconcile(
                tenant, channel=args.channel, rows=rows,
                period_start=args.period_start, period_end=args.period_end,
            )
        else:
            return 2
    except Exception as error:  # noqa: BLE001
        print(f"billing {action} failed: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


def command_identity(args: argparse.Namespace) -> int:
    from billing_platform.service import BillingService
    from identity_platform.service import IdentityService

    database = _database(args)
    control_store = ControlPlaneStore(database)
    billing = BillingService(database, control_store=control_store)
    identity = IdentityService(database, billing=billing)
    action = args.action
    try:
        if action == "revoke-issuer":
            if not args.issuer_id:
                print("revoke-issuer requires an issuer id", file=sys.stderr)
                return 2
            tenant = args.tenant_id or billing.default_tenant_id()
            result = identity.issuers.revoke_issuer(
                tenant, args.issuer_id, cascade=False if args.no_cascade else None,
                actor_type="local", actor_label="cli",
            )
        elif action == "revoke-short-keys":
            tenant = args.tenant_id or billing.default_tenant_id()
            if not any([args.issuer, args.source, args.expires_before, args.all]):
                print("revoke-short-keys requires --issuer/--source/--expires-before or --all", file=sys.stderr)
                return 2
            result = identity.issuers.bulk_revoke(
                tenant, issuer_id=args.issuer, source=args.source,
                expires_before=args.expires_before, actor_type="local", actor_label="cli",
            )
        elif action == "disable-oidc":
            if not args.tenant_id:
                print("disable-oidc requires --tenant-id", file=sys.stderr)
                return 2
            provider = identity.store.get_provider_by_tenant(args.tenant_id)
            if provider is None:
                print("OIDC provider not found", file=sys.stderr)
                return 1
            with identity.store.tx() as connection:
                connection.execute(
                    "UPDATE oidc_providers SET enabled = 0, updated_at = ? WHERE tenant_id = ?",
                    (__import__("identity_platform.store", fromlist=["now_iso"]).now_iso(), args.tenant_id),
                )
            identity.audit(
                args.tenant_id, "oidc.config.update", actor_type="local", actor_label="cli",
                target_type="provider", target_id=provider.get("id"), details={"enabled": False},
            )
            result = {"ok": True, "tenant_id": args.tenant_id, "enabled": False}
        elif action == "audit-export":
            if not args.out or args.format not in {"csv", "json"}:
                print("audit-export requires --out and --format csv|json", file=sys.stderr)
                return 2
            tenant = args.tenant_id or billing.default_tenant_id()
            events = identity.store.query_audit(
                tenant, date_from=args.date_from, date_to=args.date_to,
                action=args.action_filter, result=args.result, limit=500,
            )
            output = Path(args.out)
            if args.format == "json":
                output.write_text(
                    json.dumps({"events": events, "filter": {"tenant_id": tenant}}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            else:
                import csv
                import io

                columns = [
                    "created_at", "tenant_id", "actor_type", "actor_member_id", "actor_label",
                    "action", "target_type", "target_id", "result", "reason", "client_ip", "details",
                ]
                buffer = io.StringIO()
                writer = csv.writer(buffer)
                writer.writerow(columns)
                for event in events:
                    row = []
                    for column in columns:
                        value = event.get(column)
                        row.append(
                            json.dumps(value, ensure_ascii=False)
                            if column == "details" and not isinstance(value, str)
                            else ("" if value is None else value)
                        )
                    writer.writerow(row)
                output.write_text("\ufeff" + buffer.getvalue(), encoding="utf-8")
            result = {"ok": True, "out": str(output), "events": len(events)}
        else:
            return 2
    except Exception as error:  # noqa: BLE001
        print(f"identity {action} failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="opentalos", description=__doc__)
    parser.add_argument("--data-dir", help="OpenTalos data directory (default: user data dir)")
    sub = parser.add_subparsers(dest="command", required=True)

    quota = sub.add_parser("quota", help="show latest quota snapshots")
    quota.add_argument("--json", action="store_true")
    quota.set_defaults(func=command_quota)

    settings = sub.add_parser("settings", help="read or write application settings")
    settings.add_argument("action", choices=("list", "get", "set"))
    settings.add_argument("key", nargs="?")
    settings.add_argument("value", nargs="?")
    settings.add_argument("--json", action="store_true")
    settings.set_defaults(func=command_settings)

    profile = sub.add_parser("profile", help="list, save, or apply Agent profiles")
    profile.add_argument("action", choices=("list", "save", "use"))
    profile.add_argument("name", nargs="?")
    profile.add_argument("--json", action="store_true")
    profile.set_defaults(func=command_profile)

    service = sub.add_parser("service", help="manage the background gateway service")
    service.add_argument("action", choices=("install", "uninstall", "start", "stop", "status"))
    service.add_argument("--json", action="store_true")
    service.set_defaults(func=command_service)

    billing = sub.add_parser("billing", help="billing maintenance (close periods, reconcile, confirm orders)")
    billing.add_argument("action", choices=("close", "reconcile", "confirm-order", "verify"))
    billing.add_argument("period", nargs="?")
    billing.add_argument("--period-id")
    billing.add_argument("--tenant-id")
    billing.add_argument("--order-id")
    billing.add_argument("--txn")
    billing.add_argument("--amount-micros", type=int)
    billing.add_argument("--channel")
    billing.add_argument("--file")
    billing.add_argument("--period-start")
    billing.add_argument("--period-end")
    billing.add_argument("--json", action="store_true")
    billing.set_defaults(func=command_billing)

    identity = sub.add_parser("identity", help="enterprise identity emergency operations")
    identity.add_argument("action", choices=("revoke-issuer", "revoke-short-keys", "disable-oidc", "audit-export"))
    identity.add_argument("issuer_id", nargs="?")
    identity.add_argument("--no-cascade", action="store_true")
    identity.add_argument("--issuer")
    identity.add_argument("--tenant-id")
    identity.add_argument("--source")
    identity.add_argument("--expires-before")
    identity.add_argument("--all", action="store_true")
    identity.add_argument("--format", default="csv", choices=("csv", "json"))
    identity.add_argument("--out")
    identity.add_argument("--from", dest="date_from")
    identity.add_argument("--to", dest="date_to")
    identity.add_argument("--action-filter", dest="action_filter")
    identity.add_argument("--result")
    identity.set_defaults(func=command_identity)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "action", None) in {"get", "set"} and not args.key:
        parser.error(f"settings {args.action} requires a key")
    if getattr(args, "action", None) in {"save", "use"} and not args.name:
        parser.error(f"profile {args.action} requires a name")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
