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
