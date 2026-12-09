import json

from adapters.remote_backend import RemoteTrainingBackend


class _Response:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None

    def read(self) -> bytes:
        return self._body


def test_remote_verl_contract_with_bearer_token(tmp_path, monkeypatch) -> None:
    requests: list[tuple[str, str, str | None]] = []

    def fake_urlopen(request, timeout):
        assert timeout == 15
        method = request.get_method()
        requests.append(
            (
                method,
                request.full_url,
                request.get_header("Authorization"),
            )
        )
        if method == "POST" and request.full_url.endswith("/jobs"):
            payload = json.loads(request.data)
            assert payload["dataset_digest"] == "digest"
            return _Response({"id": "worker-1", "status": "queued"})
        if method == "GET" and request.full_url.endswith("/jobs/worker-1"):
            return _Response(
                {
                    "id": "worker-1",
                    "status": "completed",
                    "metrics": {"reward": 0.8},
                    "artifacts": [{"name": "policy", "path": "/tmp/policy"}],
                }
            )
        if request.full_url.endswith("/jobs/worker-1/cancel"):
            return _Response({"id": "worker-1", "status": "cancelled"})
        raise AssertionError(request.full_url)

    monkeypatch.setenv("AGENTRL_VERL_WORKER_URL", "http://worker.test")
    monkeypatch.setenv("AGENTRL_VERL_WORKER_TOKEN", "secret")
    monkeypatch.setattr("adapters.remote_backend.urllib.request.urlopen", fake_urlopen)
    backend = RemoteTrainingBackend("verl")
    assert backend.capability.available is True

    submitted = backend.submit(
        job_id="control-job",
        dataset_path=tmp_path / "data.jsonl",
        manifest={"dataset_digest": "digest"},
    )
    assert submitted["id"] == "worker-1"

    status = backend.status("worker-1")
    assert status["status"] == "completed"
    assert status["metrics"]["reward"] == 0.8

    cancelled = backend.cancel("worker-1")
    assert cancelled["status"] == "cancelled"
    assert [method for method, _, _ in requests] == ["POST", "GET", "POST"]
    assert all(authorization == "Bearer secret" for _, _, authorization in requests)
