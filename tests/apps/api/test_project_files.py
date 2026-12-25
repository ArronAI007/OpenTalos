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


async def _project(api: httpx.AsyncClient) -> str:
    response = await api.post("/api/projects", json={"name": "Demo Project"})
    assert response.status_code == 200
    return response.json()["id"]


async def test_project_file_upload_list_get_delete_and_isolation(api: httpx.AsyncClient) -> None:
    first = await _project(api)
    second = await _project(api)
    response = await api.post(
        f"/api/projects/{first}/files",
        files={"file": ("spec.md", b"# Spec\nbody", "text/markdown")},
    )
    assert response.status_code == 201
    created = response.json()
    assert created["name"] == "spec.md"
    assert created["size"] == len(b"# Spec\nbody")

    assert [f["id"] for f in (await api.get(f"/api/projects/{first}/files")).json()["files"]] == [created["id"]]
    detail = await api.get(f"/api/projects/{first}/files/{created['id']}")
    assert detail.status_code == 200
    assert detail.json()["content"] == "# Spec\nbody"

    assert (await api.get(f"/api/projects/{second}/files/{created['id']}")).status_code == 404
    assert (await api.delete(f"/api/projects/{first}/files/{created['id']}")).status_code == 204
    assert (await api.get(f"/api/projects/{first}/files")).json()["files"] == []


async def test_project_file_rejects_invalid_inputs(api: httpx.AsyncClient) -> None:
    project_id = await _project(api)
    assert (
        await api.post(
            f"/api/projects/{project_id}/files",
            files={"file": ("photo.png", b"\x89PNG", "image/png")},
        )
    ).status_code == 400
    assert (
        await api.post(
            f"/api/projects/{project_id}/files",
            files={"file": ("big.txt", b"x" * (512 * 1024 + 1), "text/plain")},
        )
    ).status_code == 413
    assert (
        await api.post(
            "/api/projects/no-such-project/files",
            files={"file": ("a.txt", b"hi", "text/plain")},
        )
    ).status_code == 404
