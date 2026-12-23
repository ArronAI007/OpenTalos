"""Entry point for the OpenTalos pywebview desktop application."""

from __future__ import annotations

import sys


def _run_internal_service(args: list[str]) -> int:
    import argparse
    import importlib

    from apps.runtime_paths import resource_root

    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "service",
        choices=(
            "api",
            "gateway",
            "agentrl",
            "agentrl-capture-proxy",
            "agentrl-verl-worker",
            "agentrl-eval-worker",
            "agenteval",
        ),
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parsed = parser.parse_args(args)
    import uvicorn

    service = parsed.service
    if service in {"api", "gateway"}:
        service_dir = resource_root() / "apps" / service
        if str(service_dir) not in sys.path:
            sys.path.insert(0, str(service_dir))
    if service.startswith("agentrl"):
        service_dir = resource_root() / "runtime" / "agentrl"
        if not service_dir.is_dir():
            service_dir = resource_root() / "agentrl"
        if str(service_dir) not in sys.path:
            sys.path.insert(0, str(service_dir))

    if service == "api":
        app = importlib.import_module("apps.api.main").app
    elif service == "gateway":
        app = importlib.import_module("apps.gateway.main").app
    elif service == "agentrl":
        app = importlib.import_module("main").app
    elif service == "agentrl-capture-proxy":
        app = importlib.import_module("capture_proxy").create_app()
    elif service == "agentrl-verl-worker":
        from workers.verl_worker import WorkerConfig, create_app

        app = create_app(config=WorkerConfig.from_env("verl"))
    elif service == "agentrl-eval-worker":
        from workers.eval_worker import EvalWorkerConfig, create_app

        app = create_app(config=EvalWorkerConfig.from_env())
    else:
        app = importlib.import_module("agenteval.service").app

    uvicorn.run(
        app,
        host=parsed.host,
        port=parsed.port,
        log_level="info",
    )
    return 0


# Isolated candidate-code execution for HumanEval grading and bundled local
# AgentRL demo workers in packaged builds. Keep these branches before the
# heavyweight desktop imports so each subprocess starts quickly and never
# touches the GUI or service state.
if len(sys.argv) >= 3 and sys.argv[1] == "--internal-python-script":
    import runpy
    from pathlib import Path

    _script = Path(sys.argv[2])
    sys.argv = [str(_script), *sys.argv[3:]]
    try:
        runpy.run_path(str(_script), run_name="__main__")
    except SystemExit as _exit:
        _code = _exit.code
        raise SystemExit(
            _code if isinstance(_code, int) else (0 if _code is None else 1)
        ) from None
    raise SystemExit(0)

if len(sys.argv) >= 2 and sys.argv[1] == "--internal-service":
    raise SystemExit(_run_internal_service(sys.argv[2:]))

import argparse
import importlib
import os
import signal
import sys
import threading
from pathlib import Path

from apps.desktop.bridge import DesktopBridge
from apps.desktop.config import DesktopConfig, DesktopConfigError
from apps.desktop.controller import DesktopController
from apps.desktop.single_instance import ActivationListener, send_activation
from apps.desktop.supervisor import (
    ServiceStartError,
    ServiceSupervisor,
    reap_stale_services,
    resolve_web_config,
)
from apps.desktop import platform_actions, shortcuts
from apps.desktop.snapshot import AgentSnapshot
from apps.desktop.tray import DesktopTray
from agent_platform.store import AgentPlatformStore
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore
from apps.runtime_paths import resource_root
from release_platform.installer import (
    InstallError,
    apply_install_request,
    install_request_path,
)
from release_platform.migrations import DowngradeBlockedError, ReleaseMetadataStore
from release_platform.uninstaller import SafeUninstaller
from release_platform.version import CURRENT_DATA_SCHEMA_VERSION, app_version


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OpenTalos desktop")
    parser.add_argument("--no-services", action="store_true", help="use services already running")
    parser.add_argument("--no-tray", action="store_true", help="do not create a tray icon")
    parser.add_argument("--tray-only", action="store_true", help="start with the window hidden")
    parser.add_argument("--smoke-test", action="store_true", help="exit after creating the window")
    parser.add_argument("--debug", action="store_true", help="enable pywebview developer tools")
    parser.add_argument("--url", help="override the desktop web URL")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args[:1] == ["--internal-service"]:
        return _run_internal_service(raw_args[1:])
    if "--version" in raw_args:
        print(app_version())
        return 0
    if "--uninstall" in raw_args:
        return _run_uninstaller(raw_args)
    import webview

    args = parse_args(argv)
    try:
        config = DesktopConfig.from_env()
    except (DesktopConfigError, ServiceStartError) as error:
        print(f"OpenTalos configuration error: {error}", file=sys.stderr)
        return 1

    try:
        ReleaseMetadataStore(config.data_dir).prepare(
            app_version=app_version(),
            schema_version=CURRENT_DATA_SCHEMA_VERSION,
            platform_name=sys.platform,
        )
    except (DowngradeBlockedError, RuntimeError) as error:
        print(f"OpenTalos data migration error: {error}", file=sys.stderr)
        return 1

    try:
        # Services this app started can outlive a force quit; stop them before
        # probing ports, otherwise the next start reuses an old build.
        reap_stale_services(config)
        config = resolve_web_config(config)
    except (DesktopConfigError, ServiceStartError) as error:
        print(f"OpenTalos configuration error: {error}", file=sys.stderr)
        return 1

    if send_activation(config.root, data_dir=config.data_dir):
        return 0

    controller_ref: list[DesktopController] = []
    pending_activations: list[str] = []

    def activate(message: str) -> None:
        if controller_ref:
            controller_ref[0].show_main()
        else:
            pending_activations.append(message)

    listener = ActivationListener(config.root, data_dir=config.data_dir)
    if not listener.start(activate):
        return 0

    db_path = config.data_dir / "chat.db"
    control_store = ControlPlaneStore(db_path)
    settings_store = AppSettingsStore(control_store)
    try:
        startup_settings = settings_store.get()
    except Exception:  # noqa: BLE001 - a broken settings row must not block startup
        startup_settings = {}
    # WebKitGTK only reads GPU flags before the web process starts.
    os.environ.update(platform_actions.web_environment(startup_settings))

    supervisor = (
        None
        if args.no_services
        else ServiceSupervisor(
            config,
            restart_limit=int(startup_settings.get("desktop_restart_limit") or 3),
            restart_window_seconds=int(
                startup_settings.get("desktop_restart_window_seconds") or 300
            ),
        )
    )
    if supervisor is not None:
        try:
            supervisor.start()
            supervisor.start_monitor()
        except Exception as error:
            print(f"OpenTalos startup error: {error}", file=sys.stderr)
            supervisor.stop()
            listener.stop()
            return 1

    def terminate(signum: int, frame: object) -> None:
        # SIGTERM (logout, kill, force quit) must not orphan the supervised
        # services: stop them before exiting.
        active = controller_ref[0] if controller_ref else None
        try:
            if active is not None:
                active.shutdown()
            elif supervisor is not None:
                supervisor.stop()
        finally:
            raise SystemExit(0)

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, terminate)
        except (ValueError, OSError):
            pass

    controller: DesktopController | None = None
    try:
        target_url = _desktop_entry_url(config, override=args.url)
        window = webview.create_window(
            "OpenTalos",
            target_url,
            width=1280,
            height=840,
            min_size=(900, 600),
            hidden=args.tray_only,
            js_api=DesktopBridge(),
            confirm_close=False,
            background_color="#f4f4f6",
        )
        installations = AgentPlatformStore(db_path).list_installations(installed_only=True)
        agent_paths = {
            str(item["agent_id"]): Path(item["config_path"])
            for item in installations
            if item.get("config_path")
        }
        snapshot = AgentSnapshot(config.data_dir, agent_paths)
        current = settings_store.get()
        if agent_paths:
            # Always snapshot: the user may enable restore-on-quit later in this session.
            snapshot.capture()
        if current.get("keep_awake"):
            platform_actions.apply("keep_awake", True)
        if not current.get("dock_visible", True):
            platform_actions.apply("dock_visible", False)

        controller = DesktopController(
            config,
            supervisor=supervisor,
            tray=None,
            settings=settings_store,
            confirm_quit=lambda: bool(
                window.create_confirmation_dialog("Quit OpenTalos?", "退出后本地服务也会停止。")
            ),
            snapshot=snapshot,
        )
        controller_ref.append(controller)
        controller.attach_window(window)
        controller.start_update_watcher()
        window.events.closing += controller.on_closing

        shortcuts.configure(
            controller.show_quick,
            status_sink=settings_store.set_shortcut_status,
        )
        shortcuts.apply_shortcut(str(settings_store.get().get("quick_panel_shortcut") or ""))

        if not args.no_tray:
            tray = DesktopTray(config, controller, settings=current)
            try:
                tray.start()
            except Exception as error:
                print(f"OpenTalos tray unavailable: {error}", file=sys.stderr)
            else:
                controller.tray = tray
                controller.refresh_status()

        if args.smoke_test:
            threading.Timer(1.0, window.destroy).start()

        def after_gui_start() -> None:
            if args.tray_only and controller.tray is None:
                controller.show_main()
            if pending_activations:
                controller.show_main()

        webview.start(
            func=after_gui_start,
            debug=args.debug,
            private_mode=False,
        )
    finally:
        listener.stop()
        shortcuts.stop_shortcuts()
        platform_actions.stop_runtime()
        if controller is not None:
            controller.shutdown()
        elif supervisor is not None:
            supervisor.stop()
    if install_request_path(config.data_dir).is_file():
        try:
            apply_install_request(
                data_dir=config.data_dir,
                app_dir=_installed_app_dir(),
            )
        except InstallError as error:
            print(f"OpenTalos update error: {error}", file=sys.stderr)
            return 1
    return 0


def _run_uninstaller(args: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Uninstall OpenTalos")
    parser.add_argument("--uninstall", action="store_true", required=True)
    data_group = parser.add_mutually_exclusive_group()
    data_group.add_argument("--keep-data", action="store_true")
    data_group.add_argument("--purge", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parsed = parser.parse_args(args)
    config = DesktopConfig.from_env()
    keep_data = not parsed.purge
    if not parsed.yes:
        action = "keep user data" if keep_data else "delete all OpenTalos user data"
        answer = input(f"Uninstall OpenTalos and {action}? [y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            return 1
    try:
        result = SafeUninstaller(
            data_dir=config.data_dir,
            app_dir=_installed_app_dir(),
            resource_root=config.resource_root,
        ).run(keep_data=keep_data)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"OpenTalos uninstall error: {error}", file=sys.stderr)
        return 1
    print(
        f"OpenTalos agent state restored; user data "
        f"{'removed' if result['data_removed'] else 'kept at ' + result['data_dir']}"
    )
    return 0


def _installed_app_dir() -> Path:
    executable = Path(sys.executable).resolve()
    if sys.platform == "darwin":
        for parent in executable.parents:
            if parent.suffix == ".app":
                return parent
    return executable.parent


def _desktop_entry_url(config: DesktopConfig, *, override: str | None = None) -> str:
    if override:
        return override
    # pywebview persists WebKit's cache. A version-specific entry URL prevents
    # an upgraded desktop binary from booting the previous Next.js document.
    return f"{config.web_url}/?opentalos_client={app_version()}"


if __name__ == "__main__":
    raise SystemExit(main())
