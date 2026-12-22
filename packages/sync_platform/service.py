"""Sync orchestration: conflict detection, retries, restore (015 T057)."""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore
from sync_platform.bundle import BundleError, build_bundle, read_bundle
from sync_platform.clients import GitHubClient, S3Client, SyncClientError, WebDAVClient
from sync_platform.store import SyncCredentialStore, SyncStore

META_NAME = "latest.json"

_CREDENTIAL_URL = re.compile(r"://[^/@\s]+@")
_CREDENTIAL_KV = re.compile(r"(?i)(password|passphrase|token|secret|authorization)\s*[=:]\s*\S+")


def scrub_secrets(text: str) -> str:
    """Remove credential-looking fragments from error text (FR-034)."""
    cleaned = _CREDENTIAL_URL.sub("://***@", str(text or ""))
    return _CREDENTIAL_KV.sub(r"\1=***", cleaned)


class SyncError(RuntimeError):
    def __init__(self, code: str, message: str, *, payload: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.payload = payload


class SyncService:
    def __init__(
        self,
        control: ControlPlaneStore,
        *,
        client_factory: Callable[[dict, dict], Any] | None = None,
    ) -> None:
        self.control = control
        self.settings = AppSettingsStore(control)
        self.credentials = SyncCredentialStore(control.path)
        self.runs = SyncStore(control.path)
        self._factory = client_factory or _client_for
        self._last_attempts = 1

    # ---- configuration -------------------------------------------------
    def provider(self) -> str:
        return str(self.settings.get().get("sync_provider") or "none")

    def _client(self) -> Any:
        provider = self.provider()
        settings = self.settings.get()
        if provider == "none":
            raise SyncError("sync_not_configured", "sync_provider is not set")
        password = self.credentials.get("sync_webdav_password")
        token = self.credentials.get("sync_github_token")
        try:
            return self._factory(settings, {
                "webdav_password": password, "github_token": token,
                "s3_access_key": self.credentials.get("sync_s3_access_key"),
                "s3_secret_key": self.credentials.get("sync_s3_secret_key"),
            })
        except ValueError as error:
            raise SyncError("sync_not_configured", str(error)) from error

    def _passphrase(self, override: str | None) -> str:
        value = override or self.credentials.get("sync_passphrase")
        if not value:
            raise SyncError("passphrase_required", "sync passphrase is not configured")
        return value

    # ---- operations ----------------------------------------------------
    def upload(self, files: Mapping[str, bytes], *, force: str | None = None,
               passphrase: str | None = None) -> dict:
        provider = self.provider()
        if provider == "none":
            raise SyncError("sync_not_configured", "sync_provider is not set")
        version = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
        run_id = self.runs.start_run(provider, "upload", version=version)
        attempts = 0
        try:
            client = self._client()
            phrase = self._passphrase(passphrase)
            try:
                blob, sha = build_bundle(dict(files), phrase)
            except BundleError as error:
                raise SyncError("sync_corrupt", str(error)) from error
            remote = self._read_meta(client)
            if remote and force is None and remote.get("version") != version:
                state = self.runs.get_state(provider) or {}
                if remote.get("version") != state.get("last_version"):
                    self.runs.finish_run(run_id, status="conflict", error="remote backup differs")
                    raise SyncError("conflict", "remote backup differs", payload={
                        "local": {"version": state.get("last_version"), "sha256": state.get("last_sha256")},
                        "remote": remote,
                    })
            name = f"backup-{version}.tar.zst"
            self._retry(lambda: client.put(name, blob))
            attempts = self._last_attempts
            self._retry(lambda: client.put(META_NAME, json.dumps({
                "version": version, "sha256": sha, "size": len(blob),
                "created_at": datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat(),
            }).encode()))
            head = client.head(name)
            if head is None or head.get("size") not in {None, 0, len(blob)}:
                raise SyncError("sync_corrupt", "remote size verification failed")
            self.runs.finish_run(run_id, status="ok", sha256=sha, bytes_written=len(blob), attempts=attempts)
            self.runs.set_state(provider, last_version=version, last_sha256=sha, last_direction="upload")
            return {"ok": True, "version": version, "sha256": sha, "bytes": len(blob), "attempts": attempts}
        except SyncError as error:
            if error.code == "conflict":
                raise
            self.runs.finish_run(run_id, status="failed", error=scrub_secrets(str(error)), attempts=attempts)
            raise
        except Exception as error:  # noqa: BLE001
            self.runs.finish_run(run_id, status="failed", error=scrub_secrets(str(error)), attempts=attempts)
            raise SyncError("sync_unreachable", scrub_secrets(str(error))) from error

    def download(self, *, version: str | None = None, apply: Callable[[dict[str, bytes]], Any] | None = None,
                 passphrase: str | None = None) -> dict:
        client = self._client()
        phrase = self._passphrase(passphrase)
        remote = self._read_meta(client) if version is None else {"version": version}
        if not remote:
            raise SyncError("sync_not_configured", "no remote backup found")
        name = f"backup-{remote['version']}.tar.zst"
        run_id = self.runs.start_run(self.provider(), "download", version=remote["version"])
        try:
            payload = self._retry(lambda: client.get(name))
            if payload is None:
                raise SyncError("sync_not_configured", "remote bundle is missing")
            if remote.get("sha256") and hashlib.sha256(payload).hexdigest() != remote["sha256"]:
                raise SyncError("sync_corrupt", "remote checksum mismatch")
            files = read_bundle(payload, phrase)
            restored = apply(files) if apply is not None else None
            self.runs.finish_run(run_id, status="ok", sha256=remote.get("sha256"), bytes_written=len(payload))
            self.runs.set_state(self.provider(), last_version=remote["version"],
                                last_sha256=remote.get("sha256"), last_direction="download")
            return {"ok": True, "version": remote["version"], "files": len(files),
                    "restored": restored or []}
        except BundleError as error:
            self.runs.finish_run(run_id, status="failed", error=scrub_secrets(str(error)))
            raise SyncError("sync_corrupt", str(error)) from error
        except SyncError as error:
            self.runs.finish_run(run_id, status="failed", error=scrub_secrets(str(error)))
            raise
        except Exception as error:  # noqa: BLE001
            self.runs.finish_run(run_id, status="failed", error=scrub_secrets(str(error)))
            raise SyncError("sync_unreachable", scrub_secrets(str(error))) from error

    def test_connection(self) -> dict:
        client = self._client()
        started = time.perf_counter()
        try:
            self._retry(lambda: client.head(META_NAME))
        except SyncClientError as error:
            raise SyncError("sync_unauthorized" if error.status in {401, 403} else "sync_unreachable", str(error)) from error
        return {"ok": True, "latency_ms": round((time.perf_counter() - started) * 1000)}

    def status(self) -> dict:
        provider = self.provider()
        state = self.runs.get_state(provider) or {}
        settings = self.settings.get()
        return {
            "provider": provider,
            "configured": provider != "none",
            "last_sync_at": state.get("last_sync_at"),
            "last_direction": state.get("last_direction"),
            "last_version": state.get("last_version"),
            "last_sha256": state.get("last_sha256"),
            "auto_backup": bool(settings.get("auto_backup")),
            "backup_interval_hours": settings.get("backup_interval_hours"),
        }

    # ---- helpers -------------------------------------------------------
    def _read_meta(self, client: Any) -> dict | None:
        try:
            payload = self._retry(lambda: client.get(META_NAME))
        except SyncClientError as error:
            raise SyncError("sync_unreachable", str(error)) from error
        if payload is None:
            return None
        try:
            return json.loads(payload)
        except json.JSONDecodeError as error:
            raise SyncError("sync_corrupt", "latest.json is invalid") from error

    def _retry(self, action: Callable[[], Any], attempts: int = 3) -> Any:
        delay = 1.0
        self._last_attempts = 0
        for attempt in range(1, attempts + 1):
            self._last_attempts = attempt
            try:
                return action()
            except SyncClientError as error:
                retryable = error.status is None or error.status >= 500 or error.status == 429
                if attempt == attempts or not retryable:
                    raise
            except (httpx.TransportError, OSError):
                if attempt == attempts:
                    raise
            time.sleep(delay)
            delay *= 2
        return None  # pragma: no cover


def run_scheduled_backup(service: SyncService, files: Mapping[str, bytes], *, notify=None) -> str:
    """Run one automatic backup; conflicts skip the upload and notify (FR-033)."""
    if not service.settings.get().get("auto_backup"):
        return "disabled"
    try:
        service.upload(files)
        return "ok"
    except SyncError as error:
        if error.code == "conflict":
            if notify is not None:
                notify(
                    "备份冲突",
                    "远端备份比本地新，已跳过本次自动上传；请在「同步与备份」页选择保留哪一方。",
                )
            return "conflict"
        if notify is not None:
            notify("自动备份失败", f"自动备份失败：{scrub_secrets(str(error))}")
        return "failed"


def auto_backup_due(service: SyncService, now: datetime.datetime) -> bool:
    """Interval check that also honours recent failed/conflict attempts."""
    settings = service.settings.get()
    state = service.runs.get_state(service.provider()) or {}
    last = state.get("last_sync_at")
    for run in service.runs.recent_runs(20):
        if run.get("direction") != "upload":
            continue
        started = run.get("started_at")
        if started and (last is None or started > last):
            last = started
        break
    return sync_due(settings, last, now)


def sync_due(settings: Mapping[str, Any], last_run: str | None, now: datetime.datetime) -> bool:
    if not settings.get("auto_backup"):
        return False
    if not last_run:
        return True
    try:
        previous = datetime.datetime.fromisoformat(last_run)
    except ValueError:
        return True
    if previous.tzinfo is None:
        previous = previous.replace(tzinfo=datetime.UTC)
    hours = max(1, int(settings.get("backup_interval_hours") or 24))
    return now - previous >= datetime.timedelta(hours=hours)


def _client_for(settings: dict, secrets: dict) -> Any:
    provider = settings.get("sync_provider")
    if provider == "webdav":
        url = settings.get("sync_webdav_url")
        if not url or not secrets.get("webdav_password"):
            raise ValueError("WebDAV URL and password are required")
        return WebDAVClient(url, user=settings.get("sync_webdav_user") or "", password=secrets["webdav_password"])
    if provider == "s3":
        if not settings.get("sync_s3_endpoint") or not settings.get("sync_s3_bucket"):
            raise ValueError("S3 endpoint and bucket are required")
        if not secrets.get("s3_access_key") or not secrets.get("s3_secret_key"):
            raise ValueError("S3 credentials are required")
        return S3Client(
            endpoint=settings["sync_s3_endpoint"], region=settings.get("sync_s3_region") or "us-east-1",
            bucket=settings["sync_s3_bucket"], prefix=settings.get("sync_s3_prefix") or "",
            access_key=secrets["s3_access_key"], secret_key=secrets["s3_secret_key"],
        )
    if provider == "github":
        if not settings.get("sync_github_repo") or not secrets.get("github_token"):
            raise ValueError("GitHub repository and token are required")
        return GitHubClient(
            settings["sync_github_repo"], settings.get("sync_github_path") or "backups/",
            token=secrets["github_token"],
        )
    raise ValueError("unsupported sync provider")
