import json
from pathlib import Path

import httpx

from capture_proxy import CaptureProxyConfig, create_app
from domain import Episode, TraceStep


def _config(tmp_path: Path) -> CaptureProxyConfig:
    return CaptureProxyConfig(
        capture_run_id="capture-1",
        control_plane_url="http://control.test",
        upstream_base_url="http://models.test/v1",
        tokenizer_url="http://models.test",
        agent_id="opentalos",
    )


async def test_proxy_forwards_and_finishes_canonical_episode(tmp_path: Path) -> None:
    submitted: list[dict] = []

    async def upstream_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer upstream-secret"
        payload = json.loads(request.content)
        assert payload["model"] == "test-model"
        return httpx.Response(
            200,
            json={
                "id": "completion-1",
                "model": "test-model",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "done"},
                        "finish_reason": "stop",
                        "token_ids": [4, 5],
                        "logprobs": {
                            "content": [
                                {"token": "do", "logprob": -0.1},
                                {"token": "ne", "logprob": -0.2},
                            ]
                        },
                    }
                ],
                "usage": {"completion_tokens": 2},
            },
        )

    async def control_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/capture-runs/capture-1/episodes"
        submitted.append(json.loads(request.content))
        return httpx.Response(200, json={"accepted": 1})

    config = CaptureProxyConfig(
        **{
            **_config(tmp_path).__dict__,
            "upstream_api_key": "upstream-secret",
        }
    )
    app = create_app(
        config=config,
        upstream_transport=httpx.MockTransport(upstream_handler),
        control_transport=httpx.MockTransport(control_handler),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://proxy") as client:
        response = await client.post(
            "/v1/chat/completions",
            headers={
                "X-AgentRL-Session-ID": "session-1",
                "X-AgentRL-Task-ID": "task-1",
                "X-AgentRL-Prompt-Token-IDs": "[1,2,3]",
                "X-AgentRL-Step-Index": "0",
                "X-AgentRL-Tool-Name": "finish",
            },
            json={
                "model": "test-model",
                "messages": [{"role": "user", "content": "go"}],
                "stream": False,
            },
        )
        assert response.status_code == 200
        assert response.json()["choices"][0]["message"]["content"] == "done"

        status = await client.get("/agentrl/status")
        assert status.status_code == 200
        assert status.json()["sessions"][0]["steps"] == 1

        finished = await client.post(
            "/agentrl/sessions/finish",
            json={
                "session_id": "session-1",
                "task_id": "task-1",
                "final_reward": 1.0,
            },
        )
        assert finished.status_code == 200
        assert finished.json()["step_count"] == 1

    episode = Episode.model_validate(submitted[0]["episodes"][0])
    assert episode.task_id == "task-1"
    assert episode.steps[0].prompt_token_ids == [1, 2, 3]
    assert episode.steps[0].completion_token_ids == [4, 5]
    assert episode.steps[0].logprobs == [-0.1, -0.2]
    assert episode.steps[0].tool_name == "finish"
    assert episode.steps[0].metadata["completion_text"] == "done"


async def test_proxy_uses_vllm_tokenizer_when_ids_are_absent(tmp_path: Path) -> None:
    tokenizer_calls: list[dict] = []

    async def upstream_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "hello"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    async def tokenizer_handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        tokenizer_calls.append(payload)
        if "messages" in payload:
            return httpx.Response(200, json={"tokens": [10, 11, 12]})
        return httpx.Response(200, json={"tokens": [20, 21]})

    async def control_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"accepted": 1})

    app = create_app(
        config=_config(tmp_path),
        upstream_transport=httpx.MockTransport(upstream_handler),
        tokenizer_transport=httpx.MockTransport(tokenizer_handler),
        control_transport=httpx.MockTransport(control_handler),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://proxy") as client:
        response = await client.post(
            "/v1/chat/completions",
            json={
                "model": "test-model",
                "messages": [{"role": "user", "content": "go"}],
            },
        )
        assert response.status_code == 200
        finished = await client.post(
            "/agentrl/sessions/finish",
            json={"session_id": "default", "final_reward": 0.5},
        )
        assert finished.status_code == 200

    assert tokenizer_calls[0]["messages"][0]["content"] == "go"
    assert tokenizer_calls[1]["prompt"] == "hello"


async def test_stream_aggregation_preserves_sse_chunks(tmp_path: Path) -> None:
    async def upstream_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=(
                b'data: {"model":"test","choices":[{"delta":{"content":"he"}}]}\n\n'
                b'data: {"choices":[{"delta":{"content":"llo"},"finish_reason":"stop"}]}\n\n'
                b"data: [DONE]\n\n"
            ),
        )

    async def tokenizer_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"tokens": [1, 2]})

    async def control_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"accepted": 1})

    app = create_app(
        config=_config(tmp_path),
        upstream_transport=httpx.MockTransport(upstream_handler),
        tokenizer_transport=httpx.MockTransport(tokenizer_handler),
        control_transport=httpx.MockTransport(control_handler),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://proxy") as client:
        response = await client.post(
            "/v1/chat/completions",
            json={
                "model": "test-model",
                "stream": True,
                "messages": [{"role": "user", "content": "go"}],
            },
        )
        assert "data: [DONE]" in response.text
        status = await client.get("/agentrl/status")
        assert status.json()["sessions"][0]["steps"] == 1
