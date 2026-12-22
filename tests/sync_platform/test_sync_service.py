"""Upload/download/conflict/retry semantics (015 T051)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import sync_platform.service as service_module
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore
from sync_platform.clients import SyncClientError
from sync_platform.service import SyncError, SyncService, sync_due
from sync_platform.store import SyncCredentialStore


class FakeClient:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.puts: list[str] = []
        self.failures = 0

    def put(self, name: str, data: bytes) -> dict:
        if self.failures:
            self.failures -= 1
            raise SyncClientError(503, "temporarily unavailable")
        self.objects[name] = data
        self.puts.append(name)
        return {"size": len(data)}

    def get(self, name: str) -> bytes | None:
        return self.objects.get(name)

    def head(self, name: str) -> dict | None:
        data = self.objects.get(name)
        return None if data is None else {"size": len(data)}


def _service(tmp_path: Path, client: FakeClient) -> SyncService:
    control = ControlPlaneStore(tmp_path / "chat.db")
    AppSettingsStore(control).update({"sync_provider": "webdav", "sync_webdav_url": "https://dav.example"})
    credentials = SyncCredentialStore(control.path)
    credentials.set("sync_webdav_password", "pw")
    credentials.set("sync_passphrase", "phrase")
    return SyncService(control, client_factory=lambda settings, secrets: client)


def test_upload_then_download_round_trip(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(service_module.time, "sleep", lambda _: None)
    client = FakeClient()
    service = _service(tmp_path, client)
    uploaded = service.upload({"settings.json": b'{"a":1}'})
    assert uploaded["ok"] and uploaded["attempts"] == 1
    assert client.puts[0].startswith("backup-")
    captured: dict[str, bytes] = {}
    result = service.download(apply=lambda files: captured.update(files) or ["settings"])
    assert result["files"] == 1
    assert captured == {"settings.json": b'{"a":1}'}
    assert service.status()["last_direction"] == "download"


def test_conflict_requires_force(tmp_path) -> None:
    client = FakeClient()
    service = _service(tmp_path, client)
    service.upload({"a": b"1"})
    client.objects["latest.json"] = b'{"version":"20990101T000000Z","sha256":"x","size":1}'
    with pytest.raises(SyncError) as error:
        service.upload({"a": b"2"})
    assert error.value.code == "conflict"
    assert service.upload({"a": b"2"}, force="local")["ok"] is True
    assert service.status()["last_direction"] == "upload"


def test_retry_then_success(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(service_module.time, "sleep", lambda _: None)
    client = FakeClient()
    client.failures = 2
    service = _service(tmp_path, client)
    result = service.upload({"a": b"1"})
    assert result["attempts"] == 3


def test_missing_passphrase_is_reported(tmp_path) -> None:
    client = FakeClient()
    control = ControlPlaneStore(tmp_path / "chat.db")
    AppSettingsStore(control).update({"sync_provider": "webdav", "sync_webdav_url": "https://dav.example"})
    SyncCredentialStore(control.path).set("sync_webdav_password", "pw")
    service = SyncService(control, client_factory=lambda settings, secrets: client)
    with pytest.raises(SyncError) as error:
        service.upload({"a": b"1"})
    assert error.value.code == "passphrase_required"


def test_corrupt_remote_is_rejected(tmp_path) -> None:
    client = FakeClient()
    service = _service(tmp_path, client)
    service.upload({"a": b"1"})
    meta = json.loads(client.objects["latest.json"])
    meta["sha256"] = "0" * 64
    client.objects["latest.json"] = json.dumps(meta).encode()
    with pytest.raises(SyncError) as error:
        service.download()
    assert error.value.code == "sync_corrupt"


def test_sync_due_honours_interval_and_toggle() -> None:
    import datetime

    now = datetime.datetime(2026, 12, 7, 12, tzinfo=datetime.UTC)
    assert sync_due({"auto_backup": False}, None, now) is False
    assert sync_due({"auto_backup": True, "backup_interval_hours": 24}, None, now) is True
    assert sync_due({"auto_backup": True, "backup_interval_hours": 24}, "2026-12-07T00:00:00+00:00", now) is False
    assert sync_due({"auto_backup": True, "backup_interval_hours": 6}, "2026-12-07T00:00:00+00:00", now) is True


def test_conflict_records_conflict_run(tmp_path) -> None:
    client = FakeClient()
    service = _service(tmp_path, client)
    service.upload({"a": b"1"})
    client.objects["latest.json"] = b'{"version":"20990101T000000Z","sha256":"x","size":1}'
    with pytest.raises(SyncError) as error:
        service.upload({"a": b"2"})
    assert error.value.code == "conflict"
    latest = service.runs.recent_runs(1)[0]
    assert latest["status"] == "conflict"
    assert latest["direction"] == "upload"


def test_auto_backup_conflict_skips_notifies_and_continues(tmp_path) -> None:
    from sync_platform.service import run_scheduled_backup

    client = FakeClient()
    service = _service(tmp_path, client)
    service.settings.update({"auto_backup": True})
    service.upload({"a": b"1"})
    puts_before = len(client.puts)
    client.objects["latest.json"] = b'{"version":"20990101T000000Z","sha256":"x","size":1}'
    notes: list[tuple[str, str]] = []
    status = run_scheduled_backup(
        service, {"a": b"2"}, notify=lambda title, body: notes.append((title, body))
    )
    assert status == "conflict"
    assert len(client.puts) == puts_before  # upload skipped
    latest = service.runs.recent_runs(1)[0]
    assert latest["status"] == "conflict"
    assert notes and "冲突" in notes[0][0]
    # conflict does not pause future scheduled attempts
    assert run_scheduled_backup(
        service, {"a": b"3"}, notify=lambda title, body: notes.append((title, body))
    ) == "conflict"


def test_auto_backup_failure_records_failed_run_and_notifies(tmp_path) -> None:
    from sync_platform.service import run_scheduled_backup

    client = FakeClient()
    control = ControlPlaneStore(tmp_path / "chat.db")
    AppSettingsStore(control).update(
        {"sync_provider": "webdav", "sync_webdav_url": "https://dav.example", "auto_backup": True}
    )
    SyncCredentialStore(control.path).set("sync_webdav_password", "pw")
    service = SyncService(control, client_factory=lambda settings, secrets: client)
    notes: list[tuple[str, str]] = []
    status = run_scheduled_backup(
        service, {"a": b"1"}, notify=lambda title, body: notes.append((title, body))
    )
    assert status == "failed"
    latest = service.runs.recent_runs(1)[0]
    assert latest["status"] == "failed"
    assert notes


def test_download_without_passphrase_is_rejected(tmp_path) -> None:
    client = FakeClient()
    control = ControlPlaneStore(tmp_path / "chat.db")
    AppSettingsStore(control).update({"sync_provider": "webdav", "sync_webdav_url": "https://dav.example"})
    SyncCredentialStore(control.path).set("sync_webdav_password", "pw")
    service = SyncService(control, client_factory=lambda settings, secrets: client)
    client.objects["latest.json"] = b'{"version":"20261207T000000Z","sha256":"x","size":1}'
    client.objects["backup-20261207T000000Z.tar.zst"] = b"payload"
    with pytest.raises(SyncError) as error:
        service.download()
    assert error.value.code == "passphrase_required"


def test_wrong_passphrase_download_keeps_local_state(tmp_path) -> None:
    client = FakeClient()
    service = _service(tmp_path, client)
    service.upload({"a": b"1"})
    restored: list[dict] = []
    with pytest.raises(SyncError) as error:
        service.download(apply=lambda files: restored.append(files), passphrase="wrong")
    assert error.value.code == "sync_corrupt"
    assert restored == []
    assert service.runs.recent_runs(1)[0]["status"] == "failed"


def test_auto_backup_due_uses_interval_and_recent_attempt(tmp_path) -> None:
    import datetime

    from sync_platform.service import auto_backup_due

    client = FakeClient()
    service = _service(tmp_path, client)
    service.settings.update({"auto_backup": True, "backup_interval_hours": 24})
    now = datetime.datetime.now(datetime.UTC)
    assert auto_backup_due(service, now) is True
    service.upload({"a": b"1"})
    assert auto_backup_due(service, now) is False
    assert auto_backup_due(service, now + datetime.timedelta(hours=25)) is True
