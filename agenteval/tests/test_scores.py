from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from agenteval.benchmarks import BenchmarkCatalog
from agenteval.datasets import (
    _import_from_repo,
    _parse_harbor,
    dataset_source,
    parse_benchmark_payload,
)
from agenteval.domain import (
    AgentTurnResult,
    EvalRun,
    EvalRunManifest,
    EvalTask,
    ReplyScore,
)
from agenteval.grading import grade_answer
from agenteval.leaderboard import merge_official_scores
from agenteval.scoring import compute_official_score
from agenteval.service import EvaluationService, ServiceSettings, create_app
from agenteval.service_store import EvalServiceStore


# ---------------------------------------------------------------------------
# Official score rules
# ---------------------------------------------------------------------------


def test_task_ratio_averages_trials_per_task() -> None:
    computed = compute_official_score(
        rule="task_ratio",
        tasks=[
            {"task_id": "a", "score": 1},
            {"task_id": "a", "score": 0},
            {"task_id": "b", "score": True},
        ],
    )
    # a: mean(1, 0) = 0.5; b: 1 -> mean 0.75
    assert computed["score"] == 75.0
    assert computed["samples"] == 2
    assert computed["method"] == "task_ratio"
    assert computed["details"]["trials"] == 2


def test_micro_average_weights_tasks_by_bug_count() -> None:
    computed = compute_official_score(
        rule="micro_average",
        tasks=[
            {"task_id": "agda", "bugs_total": 45, "bugs_resolved": 9},
            {"task_id": "dateutil", "bugs_total": 10, "bugs_resolved": 8},
        ],
    )
    # 17 / 55 bugs resolved
    assert computed["score"] == round(17 / 55 * 100, 2)
    assert computed["samples"] == 55
    assert computed["details"]["bugs_total"] == 55
    assert computed["details"]["bugs_resolved"] == 17


def test_micro_average_accepts_ratio_scores_and_trials() -> None:
    computed = compute_official_score(
        rule="micro_average",
        tasks=[
            {"task_id": "x", "bugs_total": 10, "score": 0.5},
            {"task_id": "x", "bugs_total": 10, "score": 1.0},
            {"task_id": "y", "bugs_total": 10, "bugs_resolved": 0},
        ],
    )
    # x: mean(5, 10) = 7.5 resolved out of 10; y: 0 out of 10
    assert computed["score"] == 37.5
    assert computed["samples"] == 20


def test_reported_score_requires_samples_and_is_bounded() -> None:
    computed = compute_official_score(rule="task_ratio", score=61.1, samples=66)
    assert computed == {
        "score": 61.1,
        "samples": 66,
        "method": "reported",
        "details": {},
    }
    with pytest.raises(ValueError, match="samples"):
        compute_official_score(rule="task_ratio", score=61.1)
    with pytest.raises(ValueError, match="0 到 100"):
        compute_official_score(rule="task_ratio", score=120, samples=5)
    with pytest.raises(ValueError, match="tasks"):
        compute_official_score(rule="task_ratio")


def test_score_rule_validation_errors() -> None:
    with pytest.raises(ValueError, match="bugs_total"):
        compute_official_score(
            rule="micro_average", tasks=[{"task_id": "a", "bugs_resolved": 1}]
        )
    with pytest.raises(ValueError, match="bugs_resolved"):
        compute_official_score(
            rule="micro_average",
            tasks=[{"task_id": "a", "bugs_total": 3, "bugs_resolved": 9}],
        )
    with pytest.raises(ValueError, match="task_id"):
        compute_official_score(rule="task_ratio", tasks=[{"score": 1}])
    with pytest.raises(ValueError, match="bugs_total 不一致"):
        compute_official_score(
            rule="micro_average",
            tasks=[
                {"task_id": "a", "bugs_total": 3, "bugs_resolved": 1},
                {"task_id": "a", "bugs_total": 4, "bugs_resolved": 1},
            ],
        )


def test_merge_official_scores_ranks_together_with_run_entries() -> None:
    run_entry = {
        "rank": 1,
        "target": {"kind": "opentalos", "target_id": "opentalos", "label": "OpenTalos", "agent_id": None},
        "runs": 2,
        "scored": 2,
        "passed": 2,
        "failed": 0,
        "pass_rate": 1.0,
        "score": 100.0,
        "avg_latency_ms": 1000.0,
        "total_tokens": 5,
        "last_run_at": "2026-12-14T00:00:00",
    }
    records = [
        {
            "target_id": "deepseek-v4.1",
            "target_label": "DeepSeek V4.1-Flash (Claude Code)",
            "score": 61.1,
            "metric": "Acc",
            "method": "reported",
            "samples": 66,
            "updated_at": "2026-12-14T01:00:00",
            "details": {},
        },
        {
            "target_id": "claude-opus",
            "target_label": "Claude Opus 5.5",
            "score": 66.4,
            "metric": "Acc",
            "method": "reported",
            "samples": 66,
            "updated_at": "2026-12-14T01:00:00",
            "details": {},
        },
    ]

    merged = merge_official_scores([run_entry], records, metric="Acc")

    assert [(item["rank"], item["target"]["label"], item["score"]) for item in merged] == [
        (1, "OpenTalos", 100.0),
        (2, "Claude Opus 5.5", 66.4),
        (3, "DeepSeek V4.1-Flash (Claude Code)", 61.1),
    ]
    official = merged[1]
    assert official["source"] == "official"
    assert official["target"]["kind"] == "official"
    assert official["metric"] == "Acc"
    assert official["passed"] is None
    assert official["avg_latency_ms"] is None
    assert official["official"]["method"] == "reported"


# ---------------------------------------------------------------------------
# Harbor task importer (Terminal-Bench 4.1 / Terminal-Bench-Science / SWE-sweep)
# ---------------------------------------------------------------------------


def _write_harbor_task(root: Path, relative: str, toml: str, instruction: str) -> Path:
    task_dir = root / relative
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / "task.toml").write_text(toml, encoding="utf-8")
    (task_dir / "instruction.md").write_text(instruction, encoding="utf-8")
    return task_dir / "task.toml"


def test_parse_harbor_task_reads_sweep_metadata(tmp_path: Path) -> None:
    path = _write_harbor_task(
        tmp_path,
        "tasks/swe-sweep__agda",
        'name = "swe-sweep__agda"\n[metadata]\nn_subtasks = 45\n'
        'upstream_task = "agda"\nclone_url = "https://github.com/agda/agda.git"\n',
        "<!-- harbor-canary -->\nFix all bugs in the repository.\n",
    )
    draft = _parse_harbor(path, tmp_path)
    assert draft is not None
    assert draft.id == "agda"
    assert draft.extra["bugs_total"] == 45
    assert draft.extra["upstream_task"] == "agda"
    assert draft.instruction == "Fix all bugs in the repository."


def test_parse_harbor_task_reads_science_domain(tmp_path: Path) -> None:
    path = _write_harbor_task(
        tmp_path,
        "tasks/engineering-sciences/chemical-engineering/reactor-safety-control",
        'schema_version = "1.0"\n[task]\nname = "terminal-bench-science/reactor-safety-control"\n'
        'description = "Design a controller."\n[metadata]\ndomain = "engineering-sciences"\n',
        "Design a controller for the reactor.\n",
    )
    draft = _parse_harbor(path, tmp_path)
    assert draft is not None
    assert draft.extra["domain"] == "engineering-sciences"
    assert draft.name == "terminal-bench-science/reactor-safety-control"


def test_swe_sweep_repo_import_builds_weighted_record_tasks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = tmp_path / "checkout"
    _write_harbor_task(
        checkout,
        "tasks/swe-sweep__agda",
        'name = "swe-sweep__agda"\n[metadata]\nn_subtasks = 45\n',
        "Fix all bugs.",
    )
    _write_harbor_task(
        checkout,
        "tasks/swe-sweep__dateutil",
        'name = "swe-sweep__dateutil"\n[metadata]\nn_subtasks = 10\n',
        "Fix all bugs.",
    )
    monkeypatch.setattr("agenteval.datasets._ensure_checkout", lambda *_a, **_k: checkout)
    catalog = BenchmarkCatalog(tmp_path / "data")
    imported = _import_from_repo(catalog, dataset_source("swe-sweep"), tmp_path)

    assert imported.task_count == 2
    tasks = catalog.load_tasks("swe-sweep")
    assert {task.id for task in tasks} == {"swe-sweep-agda", "swe-sweep-dateutil"}
    first = next(task for task in tasks if task.id == "swe-sweep-agda")
    assert first.metadata["scoring_mode"] == "record"
    assert first.metadata["bugs_total"] == 45
    assert first.metadata["benchmark_id"] == "swe-sweep"


def test_terminal_bench_science_layout_uses_nested_tasks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = tmp_path / "checkout"
    _write_harbor_task(
        checkout,
        "tasks/mathematical-sciences/number-theory/prime-sieve",
        '[task]\nname = "terminal-bench-science/prime-sieve"\ndescription = "Sieve primes."\n',
        "Implement a prime sieve.",
    )
    # archive/ and ci_checks/ copies must not be imported.
    _write_harbor_task(
        checkout,
        "archive/old-task",
        '[task]\nname = "archive/old-task"\ndescription = "old"\n',
        "old",
    )
    monkeypatch.setattr("agenteval.datasets._ensure_checkout", lambda *_a, **_k: checkout)
    catalog = BenchmarkCatalog(tmp_path / "data")
    imported = _import_from_repo(catalog, dataset_source("terminal-bench-science"), tmp_path)
    assert imported.task_count == 1
    task = catalog.load_tasks("terminal-bench-science")[0]
    assert task.id.startswith("terminal-bench-science-")
    assert task.metadata["domain"] == "mathematical-sciences"


# ---------------------------------------------------------------------------
# Math grading + manual import builders (MATH-500 / OSWorld V2.1)
# ---------------------------------------------------------------------------


def test_math_grader_normalises_fractions_and_boxed_answers() -> None:
    task = EvalTask.model_validate(
        {
            "id": "math-task",
            "name": "math",
            "turns": [{"content": "Compute."}],
            "expected_answer": {"mode": "math", "answer": r"\frac{3}{4}"},
        }
    )
    assert grade_answer(task, "Therefore the answer is 0.75.") is True
    assert grade_answer(task, r"$\dfrac{3}{4}$") is True
    assert grade_answer(task, r"\boxed{\frac{3}{4}}") is True
    assert grade_answer(task, "3/4") is True
    assert grade_answer(task, "0.7") is False
    assert grade_answer(task, "") is False

    symbolic = EvalTask.model_validate(
        {
            "id": "math-symbolic",
            "name": "math-symbolic",
            "turns": [{"content": "Simplify."}],
            "expected_answer": {"mode": "math", "answer": "x^2 + 1"},
        }
    )
    assert grade_answer(symbolic, "The result is $x^2+1$.") is True
    assert grade_answer(symbolic, "x^2+2") is False


def test_osworld_v2_rows_are_record_tasks() -> None:
    tasks = parse_benchmark_payload(
        "osworld-2.1",
        json.dumps(
            [
                {
                    "id": "task_001",
                    "instruction": "Create a pivot table in Sheet2.",
                    "snapshot": "libreoffice_calc",
                    "related_apps": ["libreoffice_calc"],
                }
            ]
        ),
    )
    assert [task.id for task in tasks] == ["osworld-2.1-task-001"]
    task = tasks[0]
    assert task.metadata["scoring_mode"] == "record"
    assert task.metadata["benchmark_id"] == "osworld-2.1"
    assert task.turns[0].content.startswith("Create a pivot table")


# ---------------------------------------------------------------------------
# Service: official score ingestion + unified leaderboard
# ---------------------------------------------------------------------------


def _service(tmp_path: Path) -> EvaluationService:
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    return EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
    )


def _install_swe_sweep(tmp_path: Path) -> None:
    catalog = BenchmarkCatalog(tmp_path / "data")
    tasks = [
        EvalTask.model_validate(
            {
                "id": f"swe-sweep-{name}",
                "name": f"SWE-sweep · {name}",
                "turns": [{"content": "Fix all bugs."}],
                "metadata": {
                    "benchmark_id": "swe-sweep",
                    "scoring_mode": "record",
                    "bugs_total": bugs,
                },
            }
        )
        for name, bugs in (("agda", 45), ("dateutil", 10))
    ]
    catalog.install_tasks("swe-sweep", tasks)


async def test_official_scores_feed_the_leaderboard(tmp_path: Path) -> None:
    _install_swe_sweep(tmp_path)
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        created = await http.post(
            "/benchmarks/swe-sweep/official-scores",
            json={
                "target_id": "deepseek-v4.1",
                "label": "DeepSeek V4.1-Flash-1214 (Claude Code)",
                "agent": "Claude Code",
                "harness": "harbor",
                "source": "https://swesweep.com",
                "tasks": [
                    {"task_id": "swe-sweep-agda", "bugs_total": 45, "bugs_resolved": 9},
                    {"task_id": "swe-sweep-dateutil", "bugs_total": 10, "bugs_resolved": 8},
                ],
            },
        )
        leaderboard = await http.get("/benchmarks/swe-sweep/leaderboard")
        listed = await http.get("/benchmarks/swe-sweep/official-scores")
        # Upsert the same target with an aggregated reported score.
        replaced = await http.post(
            "/benchmarks/swe-sweep/official-scores",
            json={"target_id": "deepseek-v4.1", "score": 30.9, "samples": 4068},
        )
        after = await http.get("/benchmarks/swe-sweep/leaderboard")
        deleted = await http.delete(
            "/benchmarks/swe-sweep/official-scores/deepseek-v4.1"
        )
        empty = await http.get("/benchmarks/swe-sweep/leaderboard")

    assert created.status_code == 201, created.text
    body = created.json()
    assert body["score"] == round(17 / 55 * 100, 2)
    assert body["samples"] == 55
    assert body["method"] == "micro_average"

    payload = leaderboard.json()
    assert payload["score_rule"] if False else payload["official_score_rule"] == "micro_average"
    assert payload["metric"] == "Bug resolved"
    entry = payload["leaderboard"][0]
    assert entry["rank"] == 1
    assert entry["target"]["kind"] == "official"
    assert entry["score"] == round(17 / 55 * 100, 2)
    assert entry["scored"] == 55
    assert entry["source"] == "official"
    assert entry["official"]["harness"] == "harbor"
    assert entry["official"]["agent"] == "Claude Code"
    assert len(listed.json()["scores"]) == 1

    assert replaced.status_code == 201
    assert replaced.json()["method"] == "reported"
    updated = after.json()["leaderboard"]
    assert len(updated) == 1
    assert updated[0]["score"] == 30.9
    assert updated[0]["scored"] == 4068
    assert deleted.status_code == 200
    assert empty.json()["leaderboard"] == []

    await service.aclose()


async def test_official_score_validation(tmp_path: Path) -> None:
    _install_swe_sweep(tmp_path)
    service = _service(tmp_path)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        unknown = await http.post(
            "/benchmarks/nope/official-scores",
            json={"target_id": "x", "score": 50, "samples": 1},
        )
        no_samples = await http.post(
            "/benchmarks/swe-sweep/official-scores",
            json={"target_id": "x", "score": 50},
        )
        bad_bugs = await http.post(
            "/benchmarks/swe-sweep/official-scores",
            json={
                "target_id": "x",
                "tasks": [{"task_id": "t1", "bugs_resolved": 2}],
            },
        )
        missing_delete = await http.delete(
            "/benchmarks/swe-sweep/official-scores/missing"
        )

    assert unknown.status_code == 404
    assert no_samples.status_code == 422
    assert "samples" in no_samples.json()["detail"]
    assert bad_bugs.status_code == 422
    assert "bugs_total" in bad_bugs.json()["detail"]
    assert missing_delete.status_code == 404

    await service.aclose()


def test_stale_checkout_with_another_source_is_recloned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Changing a benchmark's git source invalidates the cached checkout."""
    from agenteval.datasets import _ensure_checkout

    source = dataset_source("terminal-bench")
    assert source is not None
    cached = tmp_path / "datasets" / "terminal-bench"
    (cached / ".git").mkdir(parents=True)
    # Old checkout written without a marker (or for another repo) must not be
    # reused: it contains original-tasks/* and no tasks/*/task.toml.
    (cached / "original-tasks").mkdir()

    clones: list[list[str]] = []

    def fake_git(args, *, cwd=None):
        clones.append(list(args))
        if args[0] == "clone":
            target = Path(args[-1])
            (target / ".git").mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr("agenteval.datasets._git", fake_git)
    result = _ensure_checkout(source, tmp_path)

    assert result == cached
    assert clones and clones[0][0] == "clone"
    assert str(source.git.repo) in clones[0]
    marker = json.loads((cached / ".opentalos-checkout.json").read_text())
    assert marker["repo"] == source.git.repo
    assert marker["branch"] == "v4.1.0"

    # Second call reuses the fresh checkout without cloning again.
    clones.clear()
    assert _ensure_checkout(source, tmp_path) == cached
    assert clones == []


class _PassingRunner:
    async def run(self, task: EvalTask):
        return EvalRun(
            manifest=EvalRunManifest(
                task_id=task.id,
                task_name=task.name,
                task_schema_version=task.schema_version,
                base_url="http://opentalos.test",
                model_name="mock-model",
            ),
            result=AgentTurnResult(
                task_id="task-1",
                reply="done",
                status="completed",
                latency_ms=120,
                usage={"total_tokens": 12},
            ),
            score=ReplyScore(passed=True),
        )


async def test_score_matrix_puts_each_benchmark_on_its_own_rule(
    tmp_path: Path,
) -> None:
    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    service = EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
        runner_factory=lambda _client: _PassingRunner(),
    )
    catalog = BenchmarkCatalog(settings.data_dir)
    catalog.install_tasks(
        "gaia",
        [
            EvalTask.model_validate(
                {
                    "id": "gaia-1",
                    "name": "GAIA 1",
                    "turns": [{"content": "say done"}],
                    "expected_reply": {"contains": ["done"]},
                }
            )
        ],
    )
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        created = await http.post(
            "/benchmarks/gaia/runs",
            json={
                "targets": [{"kind": "opentalos", "target_id": "opentalos"}],
                "limit": 1,
            },
        )
        for run in created.json()["runs"]:
            await service.wait(run["id"])
        await http.post(
            "/benchmarks/terminal-bench/official-scores",
            json={
                "target_id": "k3.1-pro",
                "label": "K3.1 Pro",
                "agent": "Claude Code",
                "harness": "harbor",
                "score": 68.2,
                "samples": 66,
            },
        )
        await http.post(
            "/benchmarks/swe-sweep/official-scores",
            json={
                "target_id": "deepseek-v4.1",
                "label": "DeepSeek V4.1",
                "tasks": [
                    {"task_id": "swe-sweep-agda", "bugs_total": 45, "bugs_resolved": 9},
                    {"task_id": "swe-sweep-dateutil", "bugs_total": 10, "bugs_resolved": 8},
                ],
            },
        )
        await http.post(
            "/benchmarks/mmlu/official-scores",
            json={
                "target_id": "mmlu-reference",
                "label": "MMLU Reference",
                "score": 82.5,
                "samples": 14042,
            },
        )
        agent = await http.get("/benchmarks/matrix", params={"scope": "agent"})
        llm = await http.get("/benchmarks/matrix", params={"scope": "llm"})

    payload = agent.json()
    assert agent.status_code == 200
    rows = {row["id"]: row for row in payload["benchmarks"]}
    target_keys = [column["key"] for column in payload["targets"]]
    assert "opentalos:opentalos:" in target_keys
    # Agent/harness official scores are available on the Agent matrix too.
    assert "official:k3.1-pro" in target_keys
    assert "official:deepseek-v4.1" in target_keys
    assert "official:mmlu-reference" not in target_keys
    assert rows["terminal-bench"]["model_leaderboard"] is True
    tb_cell = rows["terminal-bench"]["cells"]["official:k3.1-pro"]
    assert tb_cell["score"] == 68.2
    assert tb_cell["samples"] == 66
    assert tb_cell["source"] == "official"
    assert tb_cell["avg_latency_ms"] is None
    assert tb_cell["total_tokens"] is None
    assert rows["terminal-bench"]["metric"] == "Acc"
    assert "opentalos:opentalos:" not in rows["terminal-bench"]["cells"]

    sweep_cell = rows["swe-sweep"]["cells"]["official:deepseek-v4.1"]
    assert sweep_cell["score"] == round(17 / 55 * 100, 2)
    assert sweep_cell["samples"] == 55
    assert rows["swe-sweep"]["metric"] == "Bug resolved"
    assert rows["swe-sweep"]["score_rule"] == "micro_average"

    gaia_cell = rows["gaia"]["cells"]["opentalos:opentalos:"]
    assert gaia_cell["score"] == 100.0
    assert gaia_cell["source"] == "runs"
    assert gaia_cell["avg_latency_ms"] == 120
    assert gaia_cell["total_tokens"] == 12
    assert rows["gaia"]["model_leaderboard"] is False

    assert all("llm" not in row["target_kinds"] for row in payload["benchmarks"])

    llm_payload = llm.json()
    llm_rows = {row["id"]: row for row in llm_payload["benchmarks"]}
    llm_target_keys = [column["key"] for column in llm_payload["targets"]]
    # The LLM matrix contains pure-LLM benchmark rows plus the model-release
    # leaderboard suites, aligned row-for-row with the benchmark dataset list.
    assert "official:mmlu-reference" in llm_target_keys
    assert "official:k3.1-pro" in llm_target_keys
    assert "official:deepseek-v4.1" in llm_target_keys
    assert "mmlu" in llm_rows
    assert "terminal-bench" in llm_rows
    assert "swe-sweep" in llm_rows
    assert "gaia" not in llm_rows
    mmlu_cell = llm_rows["mmlu"]["cells"]["official:mmlu-reference"]
    assert mmlu_cell["score"] == 82.5
    assert mmlu_cell["samples"] == 14042
    assert mmlu_cell["source"] == "official"
    assert llm_rows["terminal-bench"]["cells"]["official:k3.1-pro"]["score"] == 68.2
    assert llm_rows["swe-sweep"]["cells"]["official:deepseek-v4.1"]["score"] == round(17 / 55 * 100, 2)

    await service.aclose()


def test_even_sampling_spreads_preview_across_whole_task_set() -> None:
    from agenteval.service import _sample_evenly

    tasks = [
        EvalTask.model_validate(
            {"id": f"t{index}", "name": f"t{index}", "turns": [{"content": "x"}]}
        )
        for index in range(57)
    ]
    picked = _sample_evenly(tasks, 10)
    assert len(picked) == 10
    indices = [int(task.id[1:]) for task in picked]
    assert indices == sorted(indices)
    # Spread across the whole ordered set instead of taking the first 10 rows.
    assert indices[0] <= 5
    assert indices[-1] >= 50
    assert len(set(indices)) == 10
    assert _sample_evenly(tasks, 100) == tasks


# ---------------------------------------------------------------------------
# Official-metric alignment: few-shot, MATH-500, pass@k
# ---------------------------------------------------------------------------


def test_apply_few_shot_prepends_subject_demonstrations() -> None:
    from agenteval.datasets import _apply_few_shot, _mmlu_task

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
    examples = [
        {
            "question": "1 + 1 = ?",
            "choices": ["1", "2", "3", "4"],
            "answer": 1,
            "subject": "math",
        },
        {
            "question": "Which is a fruit?",
            "choices": ["car", "apple", "desk", "stone"],
            "answer": 1,
            "subject": "other",
        },
        {
            "question": "1 + 1 = ?",
            "choices": ["1", "2", "3", "4"],
            "answer": 1,
            "subject": "math",
        },
    ]
    enriched = _apply_few_shot([task], examples, shots=1, key_field="subject")
    content = enriched[0].turns[0].content
    assert "以下是 1 个示例" in content
    assert "Question: 1 + 1 = ?" in content
    assert "Answer: B" in content
    assert "现在回答新问题" in content
    assert content.endswith(task.turns[0].content)
    assert enriched[0].metadata["few_shot"] == 1
    assert enriched[0].expected_answer.answer == task.expected_answer.answer


def test_math500_row_is_graded_by_math_equivalence() -> None:
    from agenteval.datasets import _math500_task

    task = _math500_task(
        "test",
        {
            "unique_id": "alg-1",
            "problem": "Compute 1/2 + 1/4.",
            "answer": r"\frac{3}{4}",
            "subject": "Algebra",
            "level": "2",
        },
        0,
    )
    assert task is not None
    assert task.id == "math-500-alg-1"
    assert task.expected_answer.mode == "math"
    assert "请逐步推理" in task.turns[0].content
    assert grade_answer(task, r"因此答案是\boxed{\frac{3}{4}}") is True
    assert grade_answer(task, "0.75") is True
    assert grade_answer(task, "0.8") is False


def test_pass_at_k_estimator_matches_unbiased_formula() -> None:
    from agenteval.leaderboard import pass_at_k_estimate

    assert pass_at_k_estimate(10, 2, 1) == pytest.approx(0.2)
    assert pass_at_k_estimate(10, 2, 5) == pytest.approx(1 - 56 / 252)
    # n - c < k means every k-subset must contain a pass.
    assert pass_at_k_estimate(3, 1, 3) == 1.0
    assert pass_at_k_estimate(4, 0, 1) == 0.0


async def test_pass_at_k_runs_sample_tasks_and_aggregate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MODEL_PROVIDER", "openai-compatible")
    monkeypatch.setenv("MODEL_NAME", "kimi-test")
    monkeypatch.setenv("MODEL_BASE_URL", "https://api.example.test/v1")
    monkeypatch.setenv("MODEL_API_KEY", "test-key")
    monkeypatch.delenv("AGENTEVAL_LLM_TARGETS", raising=False)

    class _Client:
        model = "kimi-test"

        def __init__(self, reply: str) -> None:
            self.reply = reply

        async def complete(self, _messages, *, timeout: float):
            return self.reply, {
                "model": self.model,
                "prompt_tokens": 3,
                "completion_tokens": 1,
                "total_tokens": 4,
            }

    import itertools

    replies = itertools.cycle(["C", "A"])

    settings = ServiceSettings(
        base_url="http://opentalos.test",
        data_dir=tmp_path / "data",
        max_concurrency=1,
    )
    service = EvaluationService(
        settings,
        store=EvalServiceStore(settings.data_dir / "service.db"),
        llm_client_factory=lambda _target: _Client(next(replies)),
    )
    catalog = BenchmarkCatalog(settings.data_dir)
    tasks = [
        EvalTask.model_validate(
            {
                "id": f"humaneval-{index}",
                "name": f"HumanEval {index}",
                "turns": [{"content": "pick one"}],
                "expected_answer": {
                    "mode": "choice",
                    "answer": "C",
                    "choices": ["a", "b", "c", "d"],
                },
            }
        )
        for index in range(2)
    ]
    catalog.install_tasks("humaneval", tasks)
    app = create_app(service=service)
    transport = httpx.ASGITransport(app=app)
    target = {"kind": "llm", "target_id": "app-model", "model": "ignored"}

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        run_pass1 = await http.post(
            "/benchmarks/humaneval/runs",
            json={"targets": [target], "limit": 2, "samples_per_task": 2, "pass_k": 1},
        )
        assert run_pass1.status_code == 202, run_pass1.text
        body = run_pass1.json()
        assert body["samples_per_task"] == 2
        assert body["pass_k"] == 1
        assert len(body["runs"]) == 4  # 2 tasks x 2 trials
        for run in body["runs"]:
            await service.wait(run["id"])
        leaderboard1 = await http.get("/benchmarks/humaneval/leaderboard")

        bad_k = await http.post(
            "/benchmarks/humaneval/runs",
            json={"targets": [target], "limit": 1, "samples_per_task": 1, "pass_k": 3},
        )
        assert bad_k.status_code == 422

        # New batch for pass@2: replies cycle again (C, A, C, A).
        run_pass2 = await http.post(
            "/benchmarks/humaneval/runs",
            json={"targets": [target], "limit": 2, "samples_per_task": 2, "pass_k": 2},
        )
        for run in run_pass2.json()["runs"]:
            await service.wait(run["id"])
        leaderboard2 = await http.get("/benchmarks/humaneval/leaderboard")

    entry1 = leaderboard1.json()["leaderboard"][0]
    # Each task passed 1 of 2 trials -> pass@1 = 50%.
    assert entry1["score"] == 50.0
    assert entry1["metric"] == "pass@1"
    assert entry1["scored"] == 2
    assert entry1["total_tokens"] == 16  # 4 runs x 4 tokens
    assert entry1["trials_per_task"] == 2
    assert leaderboard1.json()["metric"] == "pass@k"

    entry2 = leaderboard2.json()["leaderboard"][0]
    # At least one of the 2 trials passed in every task -> pass@2 = 100%.
    assert entry2["score"] == 100.0
    assert entry2["metric"] == "pass@2"

    await service.aclose()


def test_thu_researchmath_rows_become_llm_tasks() -> None:
    from agenteval.datasets import parse_benchmark_payload

    tasks = parse_benchmark_payload(
        "thu-researchmath",
        json.dumps(
            [
                {"question": "12 × 12 = ?", "answer": "144"},
                {"question": "1/2 + 1/4 = ?", "answer": "3/4"},
                {"question": "missing answer"},
            ]
        ),
    )
    assert len(tasks) == 2
    assert tasks[0].expected_answer.mode == "numeric"
    assert tasks[1].expected_answer.mode == "math"
