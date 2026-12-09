from integrations.areal_entrypoint import _task_from_episode


def test_areal_entrypoint_reconstructs_task_messages_and_answer() -> None:
    episode = {
        "id": "episode-1",
        "task_id": "task-1",
        "steps": [
            {
                "metadata": {
                    "request_messages": [
                        {"role": "user", "content": "What is 6 * 7?"}
                    ]
                }
            }
        ],
        "metadata": {
            "task_input": {
                "instruction": "What is 6 * 7?",
                "answer": "42",
            }
        },
    }
    task = _task_from_episode(episode)
    assert task["task_id"] == "task-1"
    assert task["answer"] == "42"
    assert task["messages"][0]["content"] == "What is 6 * 7?"


def test_areal_entrypoint_prefers_native_request_messages() -> None:
    episode = {
        "id": "episode-2",
        "task_id": "task-2",
        "steps": [
            {
                "metadata": {
                    "request_messages": [
                        {"role": "system", "content": "be exact"},
                        {"role": "user", "content": "question"},
                    ]
                }
            }
        ],
        "metadata": {"ground_truth": "answer"},
    }
    task = _task_from_episode(episode)
    assert len(task["messages"]) == 2
    assert task["answer"] == "answer"
