import json
from pathlib import Path

import httpx

from capture_proxy import CaptureProxyConfig, create_app


async def test_dynamic_proxy_uses_run_scoped_path_and_local_tokenizer() -> None:
    submitted: list[tuple[str, dict]] = []

    async def upstream_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    async def control_handler(request: httpx.Request) -> httpx.Response:
        submitted.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"accepted": 1})

    config = CaptureProxyConfig(
        capture_run_id="",
        control_plane_url="http://control.test",
        upstream_base_url="http://models.test/v1",
        tokenizer_url="local",
    )
    app = create_app(
        config=config,
        upstream_transport=httpx.MockTransport(upstream_handler),
        control_transport=httpx.MockTransport(control_handler),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://proxy") as client:
        health = await client.get("/health")
        assert health.json()["dynamic"] is True
        response = await client.post(
            "/capture-runs/run-123/v1/chat/completions",
            headers={
                "X-AgentRL-Session-ID": "session-dyn",
                "X-AgentRL-Task-ID": "task-dyn",
            },
            json={
                "model": "test-model",
                "messages": [{"role": "user", "content": "go"}],
            },
        )
        assert response.status_code == 200
        finished = await client.post(
            "/capture-runs/run-123/agentrl/sessions/finish",
            json={
                "session_id": "session-dyn",
                "task_id": "task-dyn",
                "final_reward": 1.0,
            },
        )
        assert finished.status_code == 200
    assert submitted
    assert submitted[0][0] == "/capture-runs/run-123/episodes"
    episode = submitted[0][1]["episodes"][0]
    assert episode["task_id"] == "task-dyn"
    assert episode["steps"][0]["prompt_token_ids"]
    assert episode["steps"][0]["completion_token_ids"]
