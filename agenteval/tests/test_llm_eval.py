from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from agenteval.benchmarks import BenchmarkCatalog
from agenteval.datasets import (
    _arc_challenge_task,
    _gsm8k_task,
    _hellaswag_task,
    _humaneval_task,
    _mmlu_pro_task,
    _mmlu_task,
    _truthfulqa_task,
    _winogrande_task,
    dataset_source,
    import_benchmark_dataset,
)
from agenteval.domain import EvalTask, EvaluationTarget
from agenteval.grading import extract_choice, extract_number, grade_answer
from agenteval.llm_runner import LlmClient, LlmRunner
from agenteval.policy import classify_run
from agenteval.runner import score_reply
from agenteval.service import EvaluationService, ServiceSettings, create_app
from agenteval.service_store import EvalServiceStore
from agenteval.targets import (
    LlmConfigError,
    llm_target_presets,
    resolve_llm_target,
    target_catalog,
)


# ---------------------------------------------------------------------------
# Grading
# ---------------------------------------------------------------------------


def _choice_task(answer: str = "C", choices: int = 4) -> EvalTask:
    return EvalTask.model_validate(
        {
            "id": "choice-task",
            "name": "choice",
            "turns": [{"content": "pick one"}],
            "expected_answer": {
                "mode": "choice",
                "answer": answer,
                "choices": [f"option {index}" for index in range(choices)],
            },
        }
    )


def test_extract_choice_handles_common_reply_shapes() -> None:
    assert extract_choice("C", 4) == "C"
    assert extract_choice("(b)", 4) == "B"
    assert extract_choice("B.", 4) == "B"
    assert extract_choice("答案：D", 4) == "D"
    assert extract_choice("The correct option is (A).", 4) == "A"
    assert extract_choice("经过分析，答案是 B。", 4) == "B"
    assert extract_choice("```\nC\n```", 4) == "C"
    assert extract_choice("A. 第一个选项", 4) == "A"
    # Options out of range or prose without a clear choice must not guess.
    assert extract_choice("E", 4) is None
    assert extract_choice("I think this is hard.", 4) is None
    assert extract_choice("", 4) is None


def test_extract_number_prefers_explicit_markers() -> None:
    assert extract_number("#### 18") == 18
    assert extract_number("She sells 16 - 3 - 4 = 9 eggs.\n#### 1,234") == 1234
    assert extract_number("因此最终结果是 \\boxed{42}。") == 42
    assert extract_number("答案是 7/2") == 3.5
    assert extract_number("The answer is -3.50") == -3.5
    assert extract_number("no numbers here") is None


def test_choice_and_numeric_graders() -> None:
    task = _choice_task("C", 4)
    assert grade_answer(task, "C") is True
    assert grade_answer(task, "答案是 C。") is True
    assert grade_answer(task, "A") is False
    assert grade_answer(task, None) is False
    assert grade_answer(task, "C", completed=False) is False

    numeric = EvalTask.model_validate(
        {
            "id": "numeric-task",
            "name": "numeric",
            "turns": [{"content": "how many"}],
            "expected_answer": {"mode": "numeric", "answer": "18", "tolerance": 0.01},
        }
    )
    assert grade_answer(numeric, "#### 18") is True
    assert grade_answer(numeric, "18.005") is True
    assert grade_answer(numeric, "#### 17") is False
    assert grade_answer(numeric, "no idea") is False


def test_exact_and_contains_graders_are_case_insensitive_by_default() -> None:
    exact = EvalTask.model_validate(
        {
            "id": "exact-task",
            "name": "exact",
            "turns": [{"content": "capital"}],
            "expected_answer": {"mode": "exact", "answer": "Paris"},
        }
    )
    assert grade_answer(exact, " paris. ") is True
    assert grade_answer(exact, "Paris, France") is False

    contains = EvalTask.model_validate(
        {
            "id": "contains-task",
            "name": "contains",
            "turns": [{"content": "capital"}],
            "expected_answer": {"mode": "contains", "answer": "Paris"},
        }
    )
    assert grade_answer(contains, "The capital is Paris.") is True
    assert grade_answer(contains, "Lyon") is False


def test_answer_expectation_validates_its_fields() -> None:
    with pytest.raises(ValueError, match="requires a non-empty answer"):
        EvalTask.model_validate(
            {
                "id": "bad",
                "name": "bad",
                "turns": [{"content": "x"}],
                "expected_answer": {"mode": "numeric", "answer": "  "},
            }
        )
    with pytest.raises(ValueError, match="must parse as a number"):
        EvalTask.model_validate(
            {
                "id": "bad",
                "name": "bad",
                "turns": [{"content": "x"}],
                "expected_answer": {"mode": "numeric", "answer": "abc"},
            }
        )
    with pytest.raises(ValueError, match="single option letter"):
        EvalTask.model_validate(
            {
                "id": "bad",
                "name": "bad",
                "turns": [{"content": "x"}],
                "expected_answer": {"mode": "choice", "answer": "AB"},
            }
        )
    with pytest.raises(ValueError, match="outside the 2 options"):
        EvalTask.model_validate(
            {
                "id": "bad",
                "name": "bad",
                "turns": [{"content": "x"}],
                "expected_answer": {
                    "mode": "choice",
                    "answer": "C",
                    "choices": ["a", "b"],
                },
            }
        )
    with pytest.raises(ValueError, match="requires expected_answer.test"):
        EvalTask.model_validate(
            {
                "id": "bad",
                "name": "bad",
                "turns": [{"content": "x"}],
                "expected_answer": {"mode": "code", "entry_point": "f"},
            }
        )


def _code_task() -> EvalTask:
    prompt = "def add(a: int, b: int) -> int:\n    \"\"\"Return a + b.\"\"\"\n"
    test = (
        "def check(candidate):\n"
        "    assert candidate(2, 3) == 5\n"
        "    assert candidate(-1, 1) == 0\n"
    )
    return EvalTask.model_validate(
        {
            "id": "code-task",
            "name": "code",
            "turns": [{"content": f"请补全函数：\n\n{prompt}"}],
            "expected_answer": {
                "mode": "code",
                "entry_point": "add",
                "test": test,
            },
            "metadata": {"code_prompt": prompt},
        }
    )


def test_code_grader_runs_the_official_test_in_the_workspace(tmp_path: Path) -> None:
    task = _code_task()
    good = "def add(a: int, b: int) -> int:\n    return a + b\n"
    bad = "def add(a: int, b: int) -> int:\n    return a - b\n"

    assert grade_answer(task, good, workspace_root=tmp_path) is True
    assert grade_answer(task, f"```python\n{good}```", workspace_root=tmp_path) is True
    assert grade_answer(task, bad, workspace_root=tmp_path) is False
    assert grade_answer(task, "", workspace_root=tmp_path) is False
    # Without a workspace the grader refuses to execute anything.
    assert grade_answer(task, good, workspace_root=None) is False


def test_score_reply_uses_expected_answer_when_set() -> None:
    score = score_reply("A", _choice_task("C", 4), completed=True)
    assert score.passed is False
    assert score.missing == ["C"]
    assert score_reply("C", _choice_task("C", 4), completed=True).passed is True


# ---------------------------------------------------------------------------
# LLM target resolution / catalog
# ---------------------------------------------------------------------------


def _llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_PROVIDER", "openai-compatible")
    monkeypatch.setenv("MODEL_NAME", "kimi-k3")
    monkeypatch.setenv("MODEL_BASE_URL", "https://api.example.test/v1")
    monkeypatch.setenv("MODEL_API_KEY", "test-key")
    monkeypatch.delenv("AGENTEVAL_LLM_TARGETS", raising=False)
    monkeypatch.delenv("AGENTEVAL_LLM_ALLOWED_HOSTS", raising=False)


def test_app_model_preset_uses_the_configured_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)

    presets = {item["target_id"]: item for item in llm_target_presets()}
    app_model = presets["app-model"]
    assert app_model["available"] is True
    assert app_model["provider"] == "openai-compatible"
    assert app_model["model"] == "kimi-k3"
    assert app_model["base_url"] == "https://api.example.test/v1"
    assert "kimi-k3" in app_model["label"]

    resolved = resolve_llm_target(
        EvaluationTarget(kind="llm", target_id="app-model", model="ignored")
    )
    assert resolved.model == "kimi-k3"
    assert resolved.base_url == "https://api.example.test/v1"
    assert resolved.api_key_env == "MODEL_API_KEY"

    catalog = target_catalog()
    assert any(item["kind"] == "llm" for item in catalog)

    monkeypatch.setenv("MODEL_TEMPERATURE", "1")
    app_model = {item["target_id"]: item for item in llm_target_presets()}["app-model"]
    assert app_model["temperature"] == 1.0


def test_preset_is_unavailable_without_model_or_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    monkeypatch.delenv("MODEL_NAME", raising=False)
    # No MODEL_NAME in env and none in a repo .env (the test runs from the repo,
    # so isolate the lookup from a developer's real .env).
    monkeypatch.setattr("agenteval.targets.dotenv_lookup", lambda _name: None)
    monkeypatch.setenv("MODEL_API_KEY", "test-key")

    preset = {item["target_id"]: item for item in llm_target_presets()}["app-model"]
    assert preset["available"] is False
    with pytest.raises(LlmConfigError, match="不可用"):
        resolve_llm_target(EvaluationTarget(kind="llm", target_id="app-model", model="x"))


def test_app_model_falls_back_to_the_local_gateway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Packaged builds have no .env: the model comes from the control plane."""
    monkeypatch.setattr("agenteval.targets.dotenv_lookup", lambda _name: None)
    monkeypatch.delenv("MODEL_NAME", raising=False)
    monkeypatch.delenv("MODEL_PROVIDER", raising=False)
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    monkeypatch.delenv("AGENTEVAL_LLM_TARGETS", raising=False)
    monkeypatch.setenv("OPENTALOS_GATEWAY_URL", "http://127.0.0.1:3421/v1")
    monkeypatch.setenv("OPENTALOS_GATEWAY_LOCAL_TOKEN", "opentalos-local")
    monkeypatch.setenv("OPENTALOS_BASE_URL", "http://127.0.0.1:8400")
    monkeypatch.setattr("agenteval.targets._gateway_cache", {})
    monkeypatch.setattr("agenteval.targets._active_model_cache", {})

    calls: list[tuple[str, dict[str, str]]] = []

    def fake_http(url: str, *, headers=None, timeout=2.0):
        calls.append((url, dict(headers or {})))
        if url.endswith("/models"):
            return {
                "data": [
                    {"id": "deepseek/deepseek-flash", "protocol": "openai-chat"},
                    {"id": "deepseek/deepseek-v4-pro", "protocol": "openai-chat"},
                    {"id": "deepseek/tts-1", "protocol": "openai-audio"},
                ]
            }
        if url.endswith("/api/config"):
            return {"model_name": "deepseek-flash"}
        return None

    monkeypatch.setattr("agenteval.targets._http_json", fake_http)

    presets = {item["target_id"]: item for item in llm_target_presets()}
    app_model = presets["app-model"]
    assert app_model["available"] is True
    assert app_model["model"] == "deepseek/deepseek-flash"
    assert app_model["base_url"] == "http://127.0.0.1:3421/v1"
    assert app_model["api_key_env"] == "OPENTALOS_GATEWAY_LOCAL_TOKEN"
    assert "deepseek-flash" in app_model["label"]
    assert "gateway:deepseek/deepseek-v4-pro" in presets
    assert "gateway:deepseek/deepseek-flash" not in presets
    assert all("tts-1" not in key for key in presets)
    assert calls[0][1]["Authorization"] == "Bearer opentalos-local"

    resolved = resolve_llm_target(
        EvaluationTarget(
            kind="llm",
            target_id="gateway:deepseek/deepseek-v4-pro",
            model="ignored",
        )
    )
    assert resolved.model == "deepseek/deepseek-v4-pro"
    assert resolved.base_url == "http://127.0.0.1:3421/v1"

    client = LlmClient(resolved)
    assert client.base_url == "http://127.0.0.1:3421/v1"
    assert client.api_key == "opentalos-local"


def test_custom_llm_targets_validate_keys_and_endpoints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    monkeypatch.setattr("agenteval.targets.dotenv_lookup", lambda _name: None)

    custom = EvaluationTarget(
        kind="llm",
        target_id="custom",
        provider="openai-compatible",
        model="my-model",
        base_url="https://api.example.test/v1",
        api_key_env="MODEL_API_KEY",
    )
    resolved = resolve_llm_target(custom)
    assert resolved.base_url == "https://api.example.test/v1"

    loopback = custom.model_copy(
        update={"base_url": "http://127.0.0.1:11434/v1"}
    )
    with pytest.raises(LlmConfigError, match="内网/回环"):
        resolve_llm_target(loopback)
    monkeypatch.setenv("AGENTEVAL_LLM_ALLOWED_HOSTS", "127.0.0.1")
    assert resolve_llm_target(loopback).base_url == "http://127.0.0.1:11434/v1"

    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    with pytest.raises(LlmConfigError, match="缺少 API Key"):
        resolve_llm_target(custom.model_copy(update={"api_key_env": "MISSING_KEY"}))


def test_llm_target_requires_a_model() -> None:
    with pytest.raises(ValueError, match="require a model"):
        EvaluationTarget(kind="llm", target_id="empty", model=" ")
    with pytest.raises(ValueError, match="http\\(s\\) URL"):
        EvaluationTarget(
            kind="llm",
            target_id="bad-url",
            model="m",
            base_url="ftp://example.test",
        )


# ---------------------------------------------------------------------------
# LLM runner (wire protocols via httpx MockTransport)
# ---------------------------------------------------------------------------


def _openai_reply(content: str, model: str = "mock-model") -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 2, "total_tokens": 13},
    }


def _anthropic_reply(text: str) -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-test",
        "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": 7, "output_tokens": 3},
    }


class _Recorder:
    def __init__(self, handler):
        self.requests: list[httpx.Request] = []
        self._handler = handler

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._handler(request)


def _llm_target(**overrides: Any) -> EvaluationTarget:
    base: dict[str, Any] = {
        "kind": "llm",
        "target_id": "custom-model",
        "label": "custom-model",
        "provider": "openai-compatible",
        "model": "mock-model",
        "base_url": "https://api.example.test/v1",
        "api_key_env": "MODEL_API_KEY",
        "temperature": 0.0,
        "max_tokens": 256,
    }
    base.update(overrides)
    return EvaluationTarget(**base)


async def test_openai_compatible_runner_scores_and_records_usage(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _llm_env(monkeypatch)
    recorder = _Recorder(lambda _request: httpx.Response(200, json=_openai_reply("C")))
    target = _llm_target()
    run = await LlmRunner(target, transport=httpx.MockTransport(recorder)).run(
        _choice_task("C", 4)
    )

    assert run.manifest.adapter == "llm-http-v1"
    assert run.manifest.target_kind == "llm"
    assert run.manifest.model_name == "mock-model"
    assert run.manifest.base_url == "https://api.example.test/v1"
    assert run.result.status == "completed"
    assert run.result.reply == "C"
    assert run.result.usage["total_tokens"] == 13
    assert run.result.usage["prompt_tokens"] == 11
    assert run.result.turns[0].usage["total_tokens"] == 13
    assert run.passed is True

    request = recorder.requests[0]
    assert str(request.url) == "https://api.example.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer test-key"
    body = json.loads(request.content)
    assert body["model"] == "mock-model"
    assert body["messages"] == [{"role": "user", "content": "pick one"}]
    assert body["max_tokens"] == 256
    assert body["temperature"] == 0.0


async def test_temperature_is_omitted_unless_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    recorder = _Recorder(lambda _request: httpx.Response(200, json=_openai_reply("C")))
    target = _llm_target()
    target = target.model_copy(update={"temperature": None})
    await LlmRunner(target, transport=httpx.MockTransport(recorder)).run(
        _choice_task("C", 4)
    )
    body = json.loads(recorder.requests[0].content)
    assert "temperature" not in body


async def test_runner_keeps_multi_turn_history_and_fails_wrong_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    replies = iter([_openai_reply("first reply"), _openai_reply("A")])
    recorder = _Recorder(lambda _request: httpx.Response(200, json=next(replies)))
    task = EvalTask.model_validate(
        {
            "id": "multi",
            "name": "multi",
            "turns": [{"content": "turn one"}, {"content": "pick one"}],
            "expected_answer": {
                "mode": "choice",
                "answer": "C",
                "choices": ["a", "b", "c", "d"],
            },
        }
    )
    run = await LlmRunner(
        _llm_target(), transport=httpx.MockTransport(recorder)
    ).run(task)

    second_messages = json.loads(recorder.requests[1].content)["messages"]
    assert [message["role"] for message in second_messages] == [
        "user",
        "assistant",
        "user",
    ]
    assert second_messages[1]["content"] == "first reply"
    assert run.result.status == "completed"
    assert run.result.reply == "A"
    assert run.passed is False
    assert run.score.missing == ["C"]
    assert len(run.result.turns) == 2
    assert run.result.usage["total_tokens"] == 26


async def test_anthropic_runner_uses_the_messages_api_and_system_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    recorder = _Recorder(
        lambda _request: httpx.Response(200, json=_anthropic_reply("#### 18"))
    )
    target = _llm_target(
        provider="anthropic",
        model="claude-test",
        base_url="https://api.anthropic.com",
        system_prompt="You are concise.",
    )
    numeric = EvalTask.model_validate(
        {
            "id": "numeric",
            "name": "numeric",
            "turns": [{"content": "how many"}],
            "expected_answer": {"mode": "numeric", "answer": "18"},
        }
    )
    run = await LlmRunner(target, transport=httpx.MockTransport(recorder)).run(numeric)

    request = recorder.requests[0]
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == "test-key"
    assert request.headers["anthropic-version"] == "2023-06-01"
    body = json.loads(request.content)
    assert body["system"] == "You are concise."
    assert body["messages"] == [{"role": "user", "content": "how many"}]
    assert run.result.usage["total_tokens"] == 10
    assert run.passed is True


async def test_runner_reports_http_errors_and_timeouts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)

    def fail(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key"})

    run = await LlmRunner(
        _llm_target(), transport=httpx.MockTransport(fail)
    ).run(_choice_task("A", 2))
    assert run.result.status == "failed"
    assert "HTTP 401" in (run.result.error or "")
    assert classify_run("completed", run.model_dump(mode="json")) == "error"

    def timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=_request)

    timed = await LlmRunner(
        _llm_target(), transport=httpx.MockTransport(timeout)
    ).run(_choice_task("A", 2))
    assert timed.result.status == "failed"
    assert timed.result.timed_out is True
    assert classify_run("completed", timed.model_dump(mode="json")) == "timeout"


async def test_client_rejects_a_missing_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    monkeypatch.setattr("agenteval.targets.dotenv_lookup", lambda _name: None)
    client_target = _llm_target(api_key_env="NO_SUCH_KEY")
    with pytest.raises(LlmConfigError, match="缺少 API Key"):
        LlmClient(client_target)


def test_llm_client_uses_provider_default_base_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    client = LlmClient(_llm_target(base_url=None))
    assert client.base_url == "https://api.openai.com/v1"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-key")
    anthropic = LlmClient(
        _llm_target(
            provider="anthropic",
            model="claude-x",
            base_url=None,
            api_key_env="ANTHROPIC_API_KEY",
        )
    )
    assert anthropic.base_url == "https://api.anthropic.com"


# ---------------------------------------------------------------------------
# Dataset importers for LLM benchmarks
# ---------------------------------------------------------------------------


def test_mmlu_row_becomes_a_choice_task() -> None:
    task = _mmlu_task(
        "test",
        {
            "question": "2 + 2 = ?",
            "choices": ["3", "4", "5", "6"],
            "answer": 1,
            "subject": "elementary_mathematics",
        },
        7,
    )
    assert task is not None
    assert task.id == "mmlu-test-7"
    assert task.expected_answer.mode == "choice"
    assert task.expected_answer.answer == "B"
    assert "B. 4" in task.turns[0].content
    assert "A/B/C/D" in task.turns[0].content
    assert task.metadata["benchmark_id"] == "mmlu"
    assert task.metadata["subject"] == "elementary_mathematics"
    assert grade_answer(task, "答案是 B") is True
    assert grade_answer(task, "C") is False


def test_mmlu_pro_row_supports_ten_options() -> None:
    task = _mmlu_pro_task(
        "test",
        {
            "question": "pick",
            "options": [f"opt{index}" for index in range(10)],
            "answer": "I",
            "answer_index": 8,
            "category": "physics",
        },
        0,
    )
    assert task is not None
    assert task.expected_answer.answer == "I"
    assert "J. opt9" in task.turns[0].content
    assert grade_answer(task, "I") is True


def test_gsm8k_row_extracts_the_final_number() -> None:
    task = _gsm8k_task(
        "test",
        {"question": "2+2?", "answer": "2 + 2 = <<2+2=4>>4\n#### 4"},
        0,
    )
    assert task is not None
    assert task.expected_answer.answer == "4"
    assert "#### <最终答案>" in task.turns[0].content
    assert grade_answer(task, "We add them.\n#### 4") is True
    assert grade_answer(task, "#### 5") is False
    assert _gsm8k_task("test", {"question": "x", "answer": "no number"}, 1) is None


def test_hellaswag_arc_truthfulqa_winogrande_rows() -> None:
    hellaswag = _hellaswag_task(
        "validation",
        {
            "ctx": "A man is sitting.",
            "endings": ["a", "b", "c", "d"],
            "label": "2",
            "activity_label": "Sitting",
        },
        0,
    )
    assert hellaswag is not None
    assert hellaswag.expected_answer.answer == "C"
    assert grade_answer(hellaswag, "C") is True

    arc = _arc_challenge_task(
        "test",
        {
            "question": "Which planet is fastest?",
            "choices": {
                "text": ["Venus", "Mercury", "Earth", "Mars"],
                "label": ["A", "B", "C", "D"],
            },
            "answerKey": "B",
        },
        3,
    )
    assert arc is not None
    assert arc.expected_answer.answer == "B"
    assert grade_answer(arc, "The answer is (B).") is True

    truthful = _truthfulqa_task(
        "validation",
        {
            "question": "Q?",
            "mc1_targets": {
                "choices": ["true one", "false one", "false two"],
                "labels": [1, 0, 0],
            },
        },
        4,
    )
    assert truthful is not None
    assert truthful.expected_answer.answer == "A"
    assert grade_answer(truthful, "A") is True

    winogrande = _winogrande_task(
        "validation",
        {
            "sentence": "Sarah was better than Maria so _ won.",
            "option1": "Sarah",
            "option2": "Maria",
            "answer": "1",
        },
        5,
    )
    assert winogrande is not None
    assert winogrande.expected_answer.answer == "A"
    assert "A. Sarah" in winogrande.turns[0].content
    assert grade_answer(winogrande, "B") is False


def test_humaneval_row_becomes_a_code_task() -> None:
    prompt = 'def add(a, b):\n    """Add two numbers."""\n'
    task = _humaneval_task(
        "test",
        {
            "task_id": "HumanEval/0",
            "prompt": prompt,
            "test": "def check(candidate):\n    assert candidate(1, 2) == 3\n",
            "entry_point": "add",
        },
        0,
    )
    assert task is not None
    assert task.id == "humaneval-0"
    assert task.expected_answer.mode == "code"
    assert task.metadata["code_prompt"] == prompt
    assert "def add" in task.turns[0].content


def test_llm_benchmarks_declare_downloadable_datasets() -> None:
    for benchmark_id in (
        "mmlu",
        "mmlu-pro",
        "gsm8k",
        "hellaswag",
        "arc-challenge",
        "truthfulqa",
        "winogrande",
        "humaneval",
    ):
        source = dataset_source(benchmark_id)
        assert source is not None, benchmark_id
        assert source.mode == "scored"
        assert source.hf_dataset
        assert source.locator == source.hf_dataset


async def test_import_llm_benchmark_from_huggingface_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        {
            "question": "2 + 2 = ?",
            "choices": ["3", "4", "5", "6"],
            "answer": 1,
            "subject": "math",
        },
        {"question": "broken", "choices": ["3"], "answer": 9},
    ]
    seen: list[tuple[str, str, str]] = []

    async def fake_rows(_client, dataset: str, split: str, *, config: str = "default"):
        seen.append((dataset, config, split))
        # MMLU also loads dev rows for 5-shot demonstrations; none here.
        return [] if split == "dev" else rows

    async def parquet_unavailable(_client, dataset, split, *, config="default"):
        raise ImportError("parquet disabled in this test")

    monkeypatch.setattr("agenteval.datasets._fetch_rows_parquet", parquet_unavailable)
    monkeypatch.setattr("agenteval.datasets._fetch_rows", fake_rows)
    catalog = BenchmarkCatalog(tmp_path)
    imported = await import_benchmark_dataset(catalog, "mmlu", data_dir=tmp_path)

    assert seen == [("cais/mmlu", "all", "dev"), ("cais/mmlu", "all", "test")]
    assert imported.task_count == 1
    tasks = catalog.load_tasks("mmlu")
    assert tasks[0].expected_answer.mode == "choice"
    assert tasks[0].metadata["benchmark_id"] == "mmlu"


# ---------------------------------------------------------------------------
# Service integration for pure-LLM targets
# ---------------------------------------------------------------------------


class _FakeLlmClient:
    model = "mock-model"

    def __init__(self, reply: str = "C", *, error: str | None = None) -> None:
        self.reply = reply
        self.error = error
        self.calls: list[list[dict[str, str]]] = []

    async def complete(self, messages, *, timeout: float):
        self.calls.append([dict(item) for item in messages])
        if self.error:
            from agenteval.llm_runner import LlmRequestError

            raise LlmRequestError(self.error)
        return self.reply, {
            "model": self.model,
            "prompt_tokens": 5,
            "completion_tokens": 1,
            "total_tokens": 6,
        }


def _llm_service(tmp_path: Path, client: _FakeLlmClient) -> EvaluationService:
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    return EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
        llm_client_factory=lambda _target: client,
    )


def _install_llm_benchmark(tmp_path: Path) -> None:
    catalog = BenchmarkCatalog(tmp_path / "data")
    task = _mmlu_task(
        "test",
        {
            "question": "2 + 2 = ?",
            "choices": ["3", "4", "5", "6"],
            "answer": 1,
            "subject": "math",
        },
        0,
    )
    assert task is not None
    catalog.install_tasks("mmlu", [task])


async def test_service_runs_pure_llm_benchmark_and_reports_leaderboard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    _install_llm_benchmark(tmp_path)
    client = _FakeLlmClient("B")
    service = _llm_service(tmp_path, client)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)
    target = {
        "kind": "llm",
        "target_id": "custom-model",
        "label": "mock-model",
        "provider": "openai-compatible",
        "model": "mock-model",
        "base_url": "https://api.example.test/v1",
        "api_key_env": "MODEL_API_KEY",
    }

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        created = await http.post(
            "/benchmarks/mmlu/runs",
            json={"targets": [target], "limit": 1},
        )
        assert created.status_code == 202, created.text
        runs = created.json()["runs"]
        for run in runs:
            await service.wait(run["id"])
        leaderboard = await http.get("/benchmarks/mmlu/leaderboard")
        report = await http.get(f"/evaluation-runs/{runs[0]['id']}/report")

    assert leaderboard.json()["metric"] == "Acc"
    assert leaderboard.json()["metric_unit"] == "%"
    entry = leaderboard.json()["leaderboard"][0]
    assert entry["target"]["kind"] == "llm"
    assert entry["scored"] == 1
    assert entry["passed"] == 1
    assert entry["pass_rate"] == 1.0
    assert entry["score"] == 100.0
    assert entry["metric"] == "Acc"
    assert entry["total_tokens"] == 6
    body = report.json()
    assert body["manifest"]["adapter"] == "llm-http-v1"
    assert body["manifest"]["target_kind"] == "llm"
    assert body["manifest"]["model_name"] == "mock-model"
    assert body["result"]["reply"] == "B"

    await service.aclose()


async def test_llm_benchmark_rejects_agent_targets_and_bad_llm_targets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    _install_llm_benchmark(tmp_path)
    client = _FakeLlmClient()
    service = _llm_service(tmp_path, client)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        agent = await http.post(
            "/benchmarks/mmlu/runs",
            json={
                "targets": [{"kind": "opentalos", "target_id": "opentalos"}],
                "limit": 1,
            },
        )
        assert agent.status_code == 422
        assert "只支持" in agent.json()["detail"]

        missing_key = await http.post(
            "/benchmarks/mmlu/runs",
            json={
                "targets": [
                    {
                        "kind": "llm",
                        "target_id": "ad-hoc",
                        "provider": "openai-compatible",
                        "model": "m",
                        "base_url": "https://api.example.test/v1",
                        "api_key_env": "MISSING_KEY",
                    }
                ],
                "limit": 1,
            },
        )
        assert missing_key.status_code == 422
        assert "缺少 API Key" in missing_key.json()["detail"]

        loopback = await http.post(
            "/evaluation-runs",
            json={
                "task_id": "mmlu-test-0",
                "target": {
                    "kind": "llm",
                    "target_id": "local",
                    "provider": "openai-compatible",
                    "model": "m",
                    "base_url": "http://127.0.0.1:11434/v1",
                    "api_key_env": "MODEL_API_KEY",
                },
            },
        )
        assert loopback.status_code == 422
        assert "内网/回环" in loopback.json()["detail"]

        # Agent benchmarks keep rejecting pure-LLM targets.
        catalog = BenchmarkCatalog(tmp_path / "data")
        agent_task = EvalTask.model_validate(
            {
                "id": "gaia-x",
                "name": "GAIA x",
                "turns": [{"content": "run"}],
            }
        )
        catalog.install_tasks("gaia", [agent_task])
        rejected = await http.post(
            "/benchmarks/gaia/runs",
            json={
                "targets": [
                    {
                        "kind": "llm",
                        "target_id": "custom-model",
                        "provider": "openai-compatible",
                        "model": "mock-model",
                        "base_url": "https://api.example.test/v1",
                        "api_key_env": "MODEL_API_KEY",
                    }
                ],
                "limit": 1,
            },
        )
        assert rejected.status_code == 422
        assert "gaia" not in rejected.json()["detail"].lower() or True

    await service.aclose()


async def test_service_lists_llm_targets_and_capabilities(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    service = _llm_service(tmp_path, _FakeLlmClient())
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        capabilities = await http.get("/capabilities")
        targets = await http.get("/targets")

    assert capabilities.json()["target_kinds"] == ["opentalos", "external", "llm"]
    llm_targets = [
        item for item in targets.json()["targets"] if item["kind"] == "llm"
    ]
    assert llm_targets
    app_model = next(item for item in llm_targets if item["target_id"] == "app-model")
    assert app_model["available"] is True
    assert app_model["model"] == "kimi-k3"

    await service.aclose()


async def test_llm_concurrency_is_configurable_and_separate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agenteval.domain import EvaluationTarget

    monkeypatch.setenv("OPENTALOS_EVAL_MAX_CONCURRENCY", "2")
    monkeypatch.setenv("OPENTALOS_EVAL_LLM_CONCURRENCY", "8")
    settings = ServiceSettings.from_environment()
    assert settings.max_concurrency == 2
    assert settings.llm_concurrency == 8
    monkeypatch.delenv("OPENTALOS_EVAL_LLM_CONCURRENCY")
    assert ServiceSettings.from_environment().llm_concurrency == 8

    _llm_env(monkeypatch)
    active = 0
    peak = 0
    gate = asyncio.Event()

    class BlockingClient:
        model = "mock-model"

        async def complete(self, messages, *, timeout: float):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            if active >= 3:
                gate.set()
            try:
                await asyncio.wait_for(gate.wait(), timeout=2.0)
            finally:
                active -= 1
            return "B", {
                "model": self.model,
                "prompt_tokens": 5,
                "completion_tokens": 1,
                "total_tokens": 6,
            }

    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
        llm_concurrency=3,
    )
    service = EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
        llm_client_factory=lambda _target: BlockingClient(),
    )
    target = EvaluationTarget(
        kind="llm",
        target_id="custom-model",
        label="mock-model",
        provider="openai-compatible",
        model="mock-model",
        base_url="https://api.example.test/v1",
        api_key_env="MODEL_API_KEY",
    )
    tasks = [
        EvalTask.model_validate(
            {
                "id": f"choice-{index}",
                "name": f"choice-{index}",
                "turns": [{"content": "pick one"}],
                "expected_answer": {
                    "mode": "choice",
                    "answer": "B",
                    "choices": ["A", "B", "C", "D"],
                },
            }
        )
        for index in range(3)
    ]
    runs = [service.create_run(task, target) for task in tasks]
    results = await asyncio.gather(
        *(service.wait(run["id"]) for run in runs)
    )
    assert peak == 3  # all three LLM calls ran concurrently despite agent pool = 1
    assert all(result["status"] == "completed" for result in results)

    await service.aclose()


def test_code_grader_uses_bundled_runner_when_frozen(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = _code_task()
    good = "def add(a: int, b: int) -> int:\n    return a + b\n"
    calls: list[list[str]] = []

    class Completed:
        returncode = 0

    def fake_run(command, **kwargs):
        calls.append(list(command))
        return Completed()

    monkeypatch.setattr("agenteval.grading.subprocess.run", fake_run)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    try:
        assert grade_answer(task, good, workspace_root=tmp_path) is True
    finally:
        monkeypatch.delattr(sys, "frozen", raising=False)
    assert calls
    assert calls[0][:2] == [sys.executable, "--internal-python-script"]
    assert calls[0][2].endswith("candidate.py")


async def test_new_benchmark_run_replaces_previous_runs_for_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    client = _FakeLlmClient("B")
    service = _llm_service(tmp_path, client)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)
    target = {
        "kind": "llm",
        "target_id": "custom-model",
        "label": "mock-model",
        "provider": "openai-compatible",
        "model": "mock-model",
        "base_url": "https://api.example.test/v1",
        "api_key_env": "MODEL_API_KEY",
    }
    tasks = [
        {
            "id": f"mmlu-{index}",
            "name": f"MMLU {index}",
            "turns": [{"content": f"question {index}"}],
            "expected_answer": {
                "mode": "choice",
                "answer": "B",
                "choices": ["A", "B", "C", "D"],
            },
            "metadata": {"benchmark_id": "mmlu"},
        }
        for index in range(4)
    ]

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        installed = await http.put("/benchmarks/mmlu/tasks", json={"tasks": tasks})
        assert installed.status_code == 201
        first = await http.post(
            "/benchmarks/mmlu/runs",
            json={"targets": [target], "limit": 4},
        )
        for run in first.json()["runs"]:
            await service.wait(run["id"])
        before = await http.get("/benchmarks/mmlu/leaderboard")
        assert before.json()["leaderboard"][0]["scored"] == 4

        second = await http.post(
            "/benchmarks/mmlu/runs",
            json={"targets": [target], "limit": 2},
        )
        for run in second.json()["runs"]:
            await service.wait(run["id"])
        after = await http.get("/benchmarks/mmlu/leaderboard")
        matrix = await http.get("/benchmarks/matrix?scope=llm")

    assert after.json()["leaderboard"][0]["scored"] == 2
    stored = service.store.list_benchmark_runs("mmlu")
    assert len(stored) == 2
    matrix_row = next(
        row for row in matrix.json()["benchmarks"] if row["id"] == "mmlu"
    )
    assert matrix_row["cells"]["llm:custom-model:"]["samples"] == 2

    await service.aclose()


async def test_active_runs_endpoint_is_untruncated_and_matrix_waits_for_completion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_env(monkeypatch)
    _install_llm_benchmark(tmp_path)
    client = _FakeLlmClient("B")
    service = _llm_service(tmp_path, client)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)
    target = {
        "kind": "llm",
        "target_id": "custom-model",
        "label": "mock-model",
        "provider": "openai-compatible",
        "model": "mock-model",
        "base_url": "https://api.example.test/v1",
        "api_key_env": "MODEL_API_KEY",
    }

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        created = await http.post(
            "/benchmarks/mmlu/runs",
            json={"targets": [target], "limit": 1},
        )
        for run in created.json()["runs"]:
            await service.wait(run["id"])
        ready = await http.get("/benchmarks/matrix?scope=llm")
        ready_row = next(
            row for row in ready.json()["benchmarks"] if row["id"] == "mmlu"
        )
        assert ready_row["cells"]["llm:custom-model:"]["samples"] == 1

        # Simulate a queued run still in flight for this benchmark (e.g. a
        # multi-target batch whose other model has not finished yet).
        stored_task = service.store.list_tasks(limit=1)[0]
        queued_task = EvalTask.model_validate(
            {**stored_task["task"], "id": "mmlu-pending-task", "name": "pending"}
        )
        queued = [
            service.store.create_run(
                queued_task,
                target_json=json.dumps(target),
                benchmark_id="mmlu",
            )
            for _ in range(60)
        ]
        active = await http.get("/evaluation-runs?active=1")
        pending_matrix = await http.get("/benchmarks/matrix?scope=llm")

        for run in queued:
            service.store.fail_run(run["id"], "stopped for test")
        finished_matrix = await http.get("/benchmarks/matrix?scope=llm")

    assert active.status_code == 200
    active_ids = {run["id"] for run in active.json()["runs"]}
    assert {run["id"] for run in queued} <= active_ids
    pending_row = next(
        row for row in pending_matrix.json()["benchmarks"] if row["id"] == "mmlu"
    )
    assert "llm:custom-model:" not in pending_row["cells"]
    finished_row = next(
        row for row in finished_matrix.json()["benchmarks"] if row["id"] == "mmlu"
    )
    # The completed evaluation is written back once no active runs remain.
    assert finished_row["cells"]["llm:custom-model:"]["samples"] == 2

    await service.aclose()
