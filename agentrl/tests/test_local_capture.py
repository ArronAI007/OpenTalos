from local_capture import build_episode


def test_build_episode_from_opentalos_messages() -> None:
    episode = build_episode(
        task_id="task-1",
        agent_id="opentalos",
        model_id="opentalos",
        messages=[
            {"kind": "user", "content": "列出当前目录"},
            {
                "kind": "tool",
                "content": '{"name":"bash","arguments":{"command":"pwd"},"result":"/repo","ok":true}',
            },
            {"kind": "assistant", "content": "当前目录是 /repo。"},
        ],
        metadata={"source": "opentalos", "task_title": "目录"},
    )
    assert episode is not None
    assert episode.task_id == "task-1"
    assert episode.agent_id == "opentalos"
    assert episode.final_reward == 1.0
    assert len(episode.steps) == 2
    assert episode.steps[0].tool_name == "bash"
    assert episode.steps[0].observation == "/repo"
    assert episode.steps[0].metadata["completion_text"]
    assert episode.steps[1].metadata["completion_text"] == "当前目录是 /repo。"


def test_build_episode_from_external_agent_messages() -> None:
    episode = build_episode(
        task_id="pi:session-1",
        agent_id="pi",
        model_id="deepseek-flash",
        messages=[
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ],
        metadata={"source": "external", "external_source": "pi"},
    )
    assert episode is not None
    assert episode.agent_id == "pi"
    assert episode.steps[0].metadata["request_messages"][0]["content"] == "hello"
    assert episode.steps[0].metadata["completion_text"] == "hi"


def test_select_specific_opentalos_trace_ids(monkeypatch) -> None:
    import local_capture

    def fake_get(url: str, timeout: float = 120.0):
        if url.endswith("/api/tasks"):
            return {
                "tasks": [
                    {"id": "task-a", "title": "A", "updated_at": "2026-12-18"},
                    {"id": "task-b", "title": "B", "updated_at": "2026-12-19"},
                ]
            }
        if url.endswith("/api/tasks/task-a/messages"):
            return {
                "messages": [
                    {"kind": "user", "content": "q-a"},
                    {"kind": "assistant", "content": "a-a"},
                ]
            }
        if url.endswith("/api/tasks/task-b/messages"):
            return {
                "messages": [
                    {"kind": "user", "content": "q-b"},
                    {"kind": "assistant", "content": "a-b"},
                ]
            }
        raise AssertionError(url)

    monkeypatch.setattr(local_capture, "_get_json", fake_get)
    traces = local_capture.list_opentalos_traces()
    assert [item["id"] for item in traces] == ["task-b", "task-a"]
    episodes = local_capture.import_opentalos_episodes(trace_ids=["task-a"])
    assert [episode.task_id for episode in episodes] == ["task-a"]
    assert local_capture.import_opentalos_episodes(trace_ids=[]) == []
