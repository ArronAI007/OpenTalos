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


async def test_knowledge_searches_project_and_task_attachments(api: httpx.AsyncClient) -> None:
    project = (await api.post("/api/projects", json={"name": "Docs"})).json()
    task = (await api.post("/api/tasks", json={"agent_type": "react"})).json()
    assert (await api.patch(f"/api/tasks/{task['id']}", json={"project_id": project["id"]})).status_code == 200

    await api.post(
        f"/api/projects/{project['id']}/files",
        files={"file": ("guide.md", "部署流程：先构建镜像，再启动服务".encode("utf-8"), "text/markdown")},
    )
    await api.post(
        f"/api/tasks/{task['id']}/attachments",
        files={"file": ("notes.txt", "任务备注：部署完成后检查健康状态".encode("utf-8"), "text/plain")},
    )

    response = await api.get("/api/knowledge/search", params={"q": "部署流程", "task_id": task["id"]})
    assert response.status_code == 200
    assert response.json()["retrieval"] == "lexical"
    chunks = response.json()["chunks"]
    names = {chunk["name"] for chunk in chunks}
    assert "guide.md" in names
    assert "notes.txt" in names
    assert all(chunk["score"] > 0 for chunk in chunks)


async def test_knowledge_is_isolated_and_updates_on_delete(api: httpx.AsyncClient) -> None:
    first = (await api.post("/api/projects", json={"name": "First"})).json()
    second = (await api.post("/api/projects", json={"name": "Second"})).json()
    uploaded = (
        await api.post(
            f"/api/projects/{first['id']}/files",
            files={"file": ("alpha.md", "秘密计划 alpha".encode("utf-8"), "text/markdown")},
        )
    ).json()
    task = (await api.post("/api/tasks", json={"agent_type": "react"})).json()
    await api.patch(f"/api/tasks/{task['id']}", json={"project_id": second["id"]})

    searched = await api.get("/api/knowledge/search", params={"q": "秘密计划", "task_id": task["id"]})
    assert searched.json()["chunks"] == []
    all_chunks = await api.get("/api/knowledge/search", params={"q": "alpha", "project_id": first["id"]})
    assert [c["name"] for c in all_chunks.json()["chunks"]] == ["alpha.md"]

    await api.delete(f"/api/projects/{first['id']}/files/{uploaded['id']}")
    after = await api.get("/api/knowledge/search", params={"q": "alpha", "project_id": first["id"]})
    assert after.json()["chunks"] == []


async def test_knowledge_sources_and_reindex(api: httpx.AsyncClient) -> None:
    project = (await api.post("/api/projects", json={"name": "Docs"})).json()
    await api.post(
        f"/api/projects/{project['id']}/files",
        files={"file": ("guide.md", "部署流程与回滚步骤".encode("utf-8"), "text/markdown")},
    )
    listed = (await api.get("/api/knowledge/sources")).json()
    assert listed["total_sources"] == 1
    assert listed["total_chunks"] == 1
    assert listed["sources"][0]["name"] == "guide.md"
    assert listed["sources"][0]["source_type"] == "project_file"
    assert listed["sources"][0]["chunk_count"] == 1

    rebuilt = (await api.post("/api/knowledge/reindex")).json()
    assert rebuilt["indexed_chunks"] == 1
    assert rebuilt["total_sources"] == 1
    assert rebuilt["sources"][0]["name"] == "guide.md"


async def test_knowledge_uses_hybrid_embedding_when_configured(tmp_path: Path) -> None:
    class FakeEmbedder:
        async def embed(self, text: str) -> list[float]:
            if any(word in text for word in ("发布", "部署", "deploy", "release")):
                return [1.0, 0.0, 0.0]
            return [0.0, 1.0, 0.0]

    runtime = ChatRuntime(
        ChatStore(tmp_path / "chat.db", embedder=FakeEmbedder()),
        model_client=ModelClient(provider="mock"),
        trace_dir=tmp_path / "traces",
    )
    app = create_app(runtime)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as api:
        project = (await api.post("/api/projects", json={"name": "Release"})).json()
        await api.post(
            f"/api/projects/{project['id']}/files",
            files={"file": ("release.md", "版本发布流程说明".encode("utf-8"), "text/markdown")},
        )
        # "部署" does not appear in the file; only semantic similarity can retrieve it.
        response = await api.get(
            "/api/knowledge/search",
            params={"q": "部署", "project_id": project["id"]},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["retrieval"] == "hybrid"
        assert [chunk["name"] for chunk in payload["chunks"]] == ["release.md"]
