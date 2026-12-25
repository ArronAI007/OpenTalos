import sys
from pathlib import Path

import httpx
import pytest

_ROOT = Path(__file__).resolve().parents[3]
for _path in (_ROOT / "apps" / "api", _ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from ai.model import ModelClient  # noqa: E402
from db import ChatStore  # noqa: E402
from main import create_app  # noqa: E402
from runtime import ChatRuntime  # noqa: E402


@pytest.fixture
async def api(tmp_path: Path):
    runtime = ChatRuntime(
        ChatStore(tmp_path / "chat.db"),
        model_client=ModelClient(provider="mock"),
        trace_dir=tmp_path / "traces",
    )
    app = create_app(runtime)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


async def _task(api: httpx.AsyncClient) -> str:
    response = await api.post("/api/tasks", json={"agent_type": "react"})
    assert response.status_code == 201
    return response.json()["id"]


async def test_upload_list_get_delete_task_attachment(api: httpx.AsyncClient) -> None:
    task_id = await _task(api)
    response = await api.post(
        f"/api/tasks/{task_id}/attachments",
        files={"file": ("notes.md", b"# Hello\nworld", "text/markdown")},
    )
    assert response.status_code == 201
    created = response.json()
    assert created["name"] == "notes.md"
    assert created["size"] == len(b"# Hello\nworld")
    assert "content" not in created

    listed = await api.get(f"/api/tasks/{task_id}/attachments")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["attachments"]] == [created["id"]]

    detail = await api.get(f"/api/tasks/{task_id}/attachments/{created['id']}")
    assert detail.status_code == 200
    assert detail.json()["content"] == "# Hello\nworld"

    deleted = await api.delete(f"/api/tasks/{task_id}/attachments/{created['id']}")
    assert deleted.status_code == 204
    assert (await api.get(f"/api/tasks/{task_id}/attachments")).json()["attachments"] == []


async def test_attachment_rejects_binary_oversized_and_missing_task(api: httpx.AsyncClient) -> None:
    task_id = await _task(api)
    binary = await api.post(
        f"/api/tasks/{task_id}/attachments",
        files={"file": ("photo.png", b"\x89PNG", "image/png")},
    )
    assert binary.status_code == 400

    oversized = await api.post(
        f"/api/tasks/{task_id}/attachments",
        files={"file": ("big.txt", b"x" * (512 * 1024 + 1), "text/plain")},
    )
    assert oversized.status_code == 413

    missing = await api.post(
        "/api/tasks/no-such-task/attachments",
        files={"file": ("a.txt", b"hello", "text/plain")},
    )
    assert missing.status_code == 404


async def test_attachment_isolated_between_tasks_and_deleted_with_task(api: httpx.AsyncClient) -> None:
    first = await _task(api)
    second = await _task(api)
    created = (
        await api.post(
            f"/api/tasks/{first}/attachments",
            files={"file": ("a.txt", b"hello", "text/plain")},
        )
    ).json()
    assert (await api.get(f"/api/tasks/{second}/attachments")).json()["attachments"] == []
    assert (
        await api.get(f"/api/tasks/{second}/attachments/{created['id']}")
    ).status_code == 404
    assert (await api.delete(f"/api/tasks/{first}")).status_code == 204
    # 任务删除后附件随之删除（外键级联）
    assert (await api.get(f"/api/tasks/{first}/attachments")).status_code == 404
