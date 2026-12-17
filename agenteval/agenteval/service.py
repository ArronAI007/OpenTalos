"""Local FastAPI service for OpenTalos agent evaluation."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sqlite3
from collections.abc import Callable
from uuid import uuid4
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator

from .benchmarks import BenchmarkCatalog, STANDARD_BENCHMARKS
from .datasets import (
    dataset_source,
    import_benchmark_dataset,
    import_benchmark_payload,
)
from .gaia import import_gaia_text_tasks
from .client import OpenTalosClient
from .domain import EvalRun, EvalTask, EvaluationTarget
from .external_runner import ExternalAgentRunner
from .leaderboard import build_leaderboard, latest_target_runs, merge_official_scores
from .llm_runner import LlmRunner
from .policy import classify_run, failure_label
from .remote_datasets import import_remote_benchmark
from .runner import EvalRunner
from .scoring import compute_official_score
from .runner import write_report
from .service_store import EvalServiceStore
from .targets import resolve_llm_target, target_catalog


def _settings_path(data_dir: Path) -> Path:
    return data_dir / "settings.json"


def _read_saved_settings(data_dir: Path) -> dict[str, Any]:
    path = _settings_path(data_dir)
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _clean_timeouts(raw: Any) -> dict[str, float]:
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, float] = {}
    for key, value in raw.items():
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if isinstance(value, bool):
            continue
        if 0 < seconds <= 3600:
            clean[str(key)] = seconds
    return clean


def _save_service_settings(settings: "ServiceSettings") -> None:
    path = _settings_path(settings.data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "agent_concurrency": settings.max_concurrency,
                "llm_concurrency": settings.llm_concurrency,
                "target_timeouts": settings.target_timeouts,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


@dataclass(frozen=True)
class ServiceSettings:
    base_url: str
    data_dir: Path
    max_concurrency: int = 2
    # Pure-LLM calls are lightweight HTTP requests and can run in parallel;
    # agent/container evaluations stay on the smaller max_concurrency pool.
    llm_concurrency: int = 8
    # Saved per-preset Agent time budgets (seconds), e.g. {"pi": 600}.
    target_timeouts: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_environment(cls) -> "ServiceSettings":
        data_dir = Path(
            os.environ.get("OPENTALOS_EVAL_DATA_DIR", ".data/agent-eval")
        )
        saved = _read_saved_settings(data_dir)
        raw_agent = os.environ.get("OPENTALOS_EVAL_MAX_CONCURRENCY")
        raw_llm = os.environ.get("OPENTALOS_EVAL_LLM_CONCURRENCY")
        agent_concurrency = (
            int(raw_agent)
            if raw_agent
            else int(saved.get("agent_concurrency") or 2)
        )
        llm_concurrency = (
            int(raw_llm)
            if raw_llm
            else int(saved.get("llm_concurrency") or 8)
        )
        return cls(
            base_url=os.environ.get("OPENTALOS_BASE_URL", "http://127.0.0.1:8400"),
            data_dir=data_dir,
            max_concurrency=max(1, min(32, agent_concurrency)),
            llm_concurrency=max(1, min(32, llm_concurrency)),
            target_timeouts=_clean_timeouts(saved.get("target_timeouts")),
        )


class ResizableLimiter:
    """Async concurrency limiter whose capacity can change at runtime."""

    def __init__(self, limit: int) -> None:
        self._limit = max(1, limit)
        self._in_use = 0
        self._condition = asyncio.Condition()

    @property
    def limit(self) -> int:
        return self._limit

    async def set_limit(self, limit: int) -> None:
        async with self._condition:
            self._limit = max(1, limit)
            self._condition.notify_all()

    async def __aenter__(self) -> "ResizableLimiter":
        async with self._condition:
            await self._condition.wait_for(lambda: self._in_use < self._limit)
            self._in_use += 1
        return self

    async def __aexit__(self, *exc: object) -> None:
        async with self._condition:
            self._in_use = max(0, self._in_use - 1)
            self._condition.notify_all()


class CreateEvaluationRunRequest(BaseModel):
    task: EvalTask | None = None
    task_id: str | None = None
    target: EvaluationTarget = Field(default_factory=EvaluationTarget)

    @model_validator(mode="after")
    def exactly_one_task_source(self) -> "CreateEvaluationRunRequest":
        if (self.task is None) == (self.task_id is None):
            raise ValueError("provide exactly one of task or task_id")
        return self


class CapabilitiesResponse(BaseModel):
    schema_version: int = 1
    adapter: str = "opentalos-http-v1"
    base_url: str
    inspect_available: bool
    max_concurrency: int
    llm_concurrency: int = 8
    target_timeouts: dict[str, float] = Field(default_factory=dict)
    target_kinds: list[str] = Field(
        default_factory=lambda: ["opentalos", "external", "llm"]
    )
    benchmark_count: int = len(STANDARD_BENCHMARKS)


class InstallBenchmarkTasksRequest(BaseModel):
    tasks: list[EvalTask] = Field(min_length=1)


class BenchmarkRunRequest(BaseModel):
    targets: list[EvaluationTarget] = Field(min_length=1)
    task_ids: list[str] = Field(default_factory=list)
    # ``limit`` is how many tasks of the selected benchmark to evaluate; the UI
    # sends the full task count when the operator picks "全部".
    limit: int = Field(default=20, ge=1, le=5000)
    # pass@k benchmarks (HumanEval) sample each task n times; k picks how many
    # attempts count as solved (default pass@1 when n=1).
    samples_per_task: int = Field(default=1, ge=1, le=20)
    pass_k: int | None = Field(default=None, ge=1, le=20)


class OfficialScoreTask(BaseModel):
    task_id: str = Field(min_length=1, max_length=200)
    # 0-1 ratio or bool for task_ratio/accuracy; for SWE-sweep either this
    # fraction or bugs_resolved must be supplied.
    score: float | bool | None = None
    bugs_total: int | None = Field(default=None, ge=1)
    bugs_resolved: float | None = Field(default=None, ge=0)


class RemoteBenchmarkRequest(BaseModel):
    source: Literal["huggingface", "modelscope"]
    dataset: str = Field(min_length=1, max_length=200)
    name: str | None = Field(default=None, max_length=200)
    benchmark_id: str | None = Field(default=None, max_length=100)
    config: str | None = Field(default=None, max_length=100)
    split: str | None = Field(default=None, max_length=100)
    question_field: str | None = Field(default=None, max_length=100)
    answer_field: str | None = Field(default=None, max_length=100)
    choices_field: str | None = Field(default=None, max_length=100)
    limit: int | None = Field(default=None, ge=1, le=100000)


class OfficialScoreRequest(BaseModel):
    target_id: str = Field(min_length=1, max_length=200)
    label: str | None = Field(default=None, max_length=200)
    agent: str | None = Field(default=None, max_length=200)
    harness: str | None = Field(default=None, max_length=200)
    source: str | None = Field(default=None, max_length=500)
    tasks: list[OfficialScoreTask] = Field(default_factory=list)
    score: float | None = Field(default=None, ge=0, le=100)
    samples: int | None = Field(default=None, ge=1)


class EvaluationSettingsRequest(BaseModel):
    agent_concurrency: int | None = Field(default=None, ge=1, le=32)
    llm_concurrency: int | None = Field(default=None, ge=1, le=32)
    target_timeouts: dict[str, float | None] | None = None


RunnerFactory = Callable[[OpenTalosClient], Any]
LlmClientFactory = Callable[[EvaluationTarget], Any]


class EvaluationService:
    def __init__(
        self,
        settings: ServiceSettings,
        *,
        store: EvalServiceStore | None = None,
        runner_factory: RunnerFactory | None = None,
        llm_client_factory: LlmClientFactory | None = None,
    ) -> None:
        self.settings = settings
        self.store = store or EvalServiceStore(settings.data_dir / "service.db")
        self.runner_factory = runner_factory
        self.llm_client_factory = llm_client_factory
        self._semaphore = ResizableLimiter(settings.max_concurrency)
        self._llm_semaphore = ResizableLimiter(settings.llm_concurrency)
        self._tasks: dict[str, asyncio.Task[None]] = {}

    async def set_concurrency(
        self,
        *,
        agent_concurrency: int | None = None,
        llm_concurrency: int | None = None,
    ) -> None:
        if agent_concurrency is not None:
            await self._semaphore.set_limit(agent_concurrency)
        if llm_concurrency is not None:
            await self._llm_semaphore.set_limit(llm_concurrency)

    def capabilities(self) -> CapabilitiesResponse:
        return CapabilitiesResponse(
            base_url=self.settings.base_url,
            inspect_available=importlib.util.find_spec("inspect_ai") is not None,
            max_concurrency=self._semaphore.limit,
            llm_concurrency=self._llm_semaphore.limit,
            target_timeouts=dict(self.settings.target_timeouts),
        )

    def create_run(
        self,
        task: EvalTask,
        target: EvaluationTarget | None = None,
        *,
        batch_id: str | None = None,
        trial_index: int = 0,
        trial_total: int = 1,
        pass_k: int = 1,
    ) -> dict[str, Any]:
        resolved_target = target or EvaluationTarget(
            kind="opentalos",
            target_id="opentalos",
            agent_id=task.agent_id,
        )
        if resolved_target.kind == "llm":
            # Fail fast: a missing key or blocked endpoint must surface here,
            # not as N identical failed runs.
            resolved_target = resolve_llm_target(resolved_target)
        benchmark_id = task.metadata.get("benchmark_id")
        run = self.store.create_run(
            task,
            target_json=resolved_target.model_dump_json(
                exclude={"command", "env"}
            ),
            benchmark_id=str(benchmark_id) if benchmark_id is not None else None,
            batch_id=batch_id,
            trial_index=trial_index,
            trial_total=trial_total,
            pass_k=pass_k,
        )
        self._tasks[run["id"]] = asyncio.create_task(
            self._execute(run["id"], task, resolved_target)
        )
        return run

    async def wait(self, run_id: str) -> dict[str, Any]:
        task = self._tasks.get(run_id)
        if task is not None:
            await task
        run = self.store.get_run(run_id)
        if run is None:
            raise KeyError(run_id)
        return run

    async def aclose(self) -> None:
        pending = [task for task in self._tasks.values() if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._tasks.clear()

    async def _run_native(
        self,
        task: EvalTask,
        target: EvaluationTarget,
    ) -> EvalRun:
        if target.kind == "llm":
            return await LlmRunner(
                target,
                client_factory=self.llm_client_factory,
            ).run(task)
        if target.kind == "external":
            return await ExternalAgentRunner(target).run(task)
        async with OpenTalosClient(self.settings.base_url) as client:
            return await EvalRunner(client, target=target).run(task)

    async def _execute(
        self,
        run_id: str,
        task: EvalTask,
        target: EvaluationTarget,
    ) -> None:
        semaphore = (
            self._llm_semaphore if target.kind == "llm" else self._semaphore
        )
        try:
            async with semaphore:
                self.store.start_run(run_id)
                if target.kind == "llm":
                    # Pure-LLM calls need neither Inspect AI nor the OpenTalos
                    # HTTP client: direct calls keep per-turn latency and token
                    # accounting intact.
                    run = await self._run_native(task, target)
                elif self.runner_factory is None:
                    try:
                        from .inspect_adapter import run_inspect_eval_record
                        run = await asyncio.to_thread(
                            run_inspect_eval_record,
                            task,
                            base_url=self.settings.base_url,
                            log_dir=self.settings.data_dir / "inspect-logs",
                            target=target,
                        )
                    except Exception as error:  # noqa: BLE001 - fallback to native
                        # Packaged builds may omit an Inspect AI submodule
                        # (e.g. inspect_ai._display). The native runners use the
                        # same deterministic scorer and keep evaluation usable.
                        if isinstance(error, ImportError) or "inspect_ai" in str(error):
                            run = await self._run_native(task, target)
                        else:
                            raise
                else:
                    if target.kind != "opentalos":
                        raise RuntimeError(
                            "injected runner_factory only supports OpenTalos targets"
                        )
                    async with OpenTalosClient(self.settings.base_url) as client:
                        run = await self.runner_factory(client).run(task)
                run.manifest.target_kind = target.kind
                run.manifest.target_id = target.target_id
                run.manifest.target_label = target.label
                run.manifest.agent_id = target.agent_id
                benchmark_id = task.metadata.get("benchmark_id")
                run.manifest.benchmark_id = (
                    str(benchmark_id) if benchmark_id is not None else None
                )
                run.manifest.run_id = run_id
                report_path = write_report(run, self.settings.data_dir / "reports")
                self.store.complete_run(run, report_path=report_path)
        except asyncio.CancelledError:
            self.store.fail_run(run_id, "evaluation service stopped before run completed")
            raise
        except Exception as error:  # noqa: BLE001 - failures are part of the service record
            self.store.fail_run(run_id, str(error))
        finally:
            self._tasks.pop(run_id, None)


def create_app(
    *,
    settings: ServiceSettings | None = None,
    service: EvaluationService | None = None,
) -> FastAPI:
    resolved_settings = settings or ServiceSettings.from_environment()
    evaluation = service or EvaluationService(resolved_settings)
    benchmarks = BenchmarkCatalog(evaluation.settings.data_dir)
    known_task_ids = evaluation.store.task_ids()
    for benchmark in benchmarks.list():
        if not benchmark.installed:
            continue
        tasks = benchmarks.load_tasks(
            benchmark.id,
            limit=max(1, benchmark.task_count),
        )
        missing = [task for task in tasks if task.id not in known_task_ids]
        if missing:
            evaluation.store.create_tasks(missing)
            known_task_ids.update(task.id for task in missing)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await evaluation.aclose()

    app = FastAPI(title="OpenTalos Agent Evaluation", lifespan=lifespan)
    app.state.evaluation_service = evaluation
    cors_origins = [
        origin.strip()
        for origin in os.environ.get("CORS_ORIGINS", "http://localhost:3010").split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/capabilities", response_model=CapabilitiesResponse)
    async def capabilities() -> CapabilitiesResponse:
        return evaluation.capabilities()

    @app.get("/targets")
    async def targets() -> dict[str, Any]:
        return {"targets": target_catalog(evaluation.settings.target_timeouts)}

    @app.get("/settings")
    async def get_settings() -> dict[str, Any]:
        return {
            "agent_concurrency": evaluation.settings.max_concurrency,
            "llm_concurrency": evaluation.settings.llm_concurrency,
            "target_timeouts": evaluation.settings.target_timeouts,
        }

    @app.put("/settings")
    async def update_settings(request: EvaluationSettingsRequest) -> dict[str, Any]:
        current = evaluation.settings
        agent_concurrency = (
            request.agent_concurrency
            if request.agent_concurrency is not None
            else current.max_concurrency
        )
        llm_concurrency = (
            request.llm_concurrency
            if request.llm_concurrency is not None
            else current.llm_concurrency
        )
        timeouts = dict(current.target_timeouts)
        if request.target_timeouts is not None:
            for target_id, raw_seconds in request.target_timeouts.items():
                if not target_id or len(target_id) > 80:
                    raise HTTPException(422, "invalid target id for timeout")
                if raw_seconds is None:
                    timeouts.pop(target_id, None)
                    continue
                if not 0 < float(raw_seconds) <= 3600:
                    raise HTTPException(422, "timeout must be between 1 and 3600 seconds")
                timeouts[target_id] = float(raw_seconds)
        await evaluation.set_concurrency(
            agent_concurrency=agent_concurrency,
            llm_concurrency=llm_concurrency,
        )
        evaluation.settings = replace(
            current,
            max_concurrency=agent_concurrency,
            llm_concurrency=llm_concurrency,
            target_timeouts=timeouts,
        )
        _save_service_settings(evaluation.settings)
        return {
            "agent_concurrency": agent_concurrency,
            "llm_concurrency": llm_concurrency,
            "target_timeouts": timeouts,
        }

    @app.get("/benchmarks")
    async def list_benchmarks() -> dict[str, Any]:
        items = []
        for listing in benchmarks.list():
            item = listing.model_dump(mode="json")
            source = dataset_source(listing.id)
            # Single source of truth: the dataset registry decides what can be
            # downloaded, not each catalog entry.
            item["remote_dataset"] = source.locator if source else None
            item["dataset_label"] = source.label if source else None
            item["dataset_mode"] = source.mode if source else None
            item["dataset_license"] = source.license if source else None
            # Why an automatic download is (not) possible, in one line.
            item["dataset_note"] = source.note if source else listing.install_hint
            items.append(item)
        return {"benchmarks": items}

    @app.get("/benchmarks/{benchmark_id}/tasks")
    async def benchmark_tasks(
        benchmark_id: str,
        limit: int = Query(default=200, ge=1, le=1000),
    ) -> dict[str, Any]:
        try:
            tasks = benchmarks.load_tasks(benchmark_id, limit=limit)
        except KeyError as error:
            raise HTTPException(404, "benchmark task set is not installed") from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return {"tasks": [task.model_dump(mode="json") for task in tasks]}

    @app.put("/benchmarks/{benchmark_id}/tasks", status_code=201)
    async def install_benchmark_tasks(
        benchmark_id: str,
        request: InstallBenchmarkTasksRequest,
    ) -> dict[str, Any]:
        try:
            count = benchmarks.install_tasks(benchmark_id, request.tasks)
        except KeyError as error:
            raise HTTPException(404, "benchmark not found") from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        evaluation.store.create_tasks(
            benchmarks.load_tasks(benchmark_id, limit=len(request.tasks))
        )
        return {"benchmark_id": benchmark_id, "task_count": count}

    def _benchmark_entries(benchmark_id: str, listing: Any) -> list[dict[str, Any]]:
        """Merged run + official-score leaderboard for one benchmark."""
        metric = listing.metric or "Pass rate"
        # While this benchmark still has queued/running work in the latest
        # batch, withhold its local results so the score table only receives
        # fully completed evaluations (official reference cells stay visible).
        leaderboard = (
            []
            if evaluation.store.benchmark_has_active_runs(benchmark_id)
            else build_leaderboard(
                evaluation.store.list_benchmark_runs(benchmark_id),
                score_rule=listing.score_rule,
            )
        )
        merged = merge_official_scores(
            leaderboard,
            evaluation.store.list_official_scores(benchmark_id),
            metric=metric,
        )
        for entry in merged:
            entry["benchmark_id"] = benchmark_id
            entry["benchmark_name"] = listing.name
            if entry.get("source") != "official" and listing.score_rule == "pass_at_k":
                entry["metric"] = f"pass@{int(entry.get('pass_k') or 1)}"
            else:
                entry["metric"] = entry.get("metric") or metric
            entry["metric_unit"] = "%"
        return merged

    @app.get("/benchmarks/{benchmark_id}/leaderboard")
    async def benchmark_leaderboard(benchmark_id: str) -> dict[str, Any]:
        try:
            benchmarks.get(benchmark_id)
        except KeyError as error:
            raise HTTPException(404, "benchmark not found") from error
        listing = next(
            item for item in benchmarks.list() if item.id == benchmark_id
        )
        metric = listing.metric or "Pass rate"
        leaderboard = _benchmark_entries(benchmark_id, listing)
        return {
            "benchmark_id": benchmark_id,
            "benchmark_name": listing.name,
            "metric": metric,
            "metric_unit": "%",
            "official_score_rule": listing.score_rule,
            "leaderboard": leaderboard,
        }

    @app.get("/benchmarks/matrix")
    async def benchmark_matrix(
        scope: str | None = Query(default=None, pattern="^(llm|agent)$"),
    ) -> dict[str, Any]:
        """Industry-style score matrix: rows = benchmarks, columns = targets.

        Every cell is the 0-100 score computed with that benchmark's own rule
        (official-score aggregation or service-graded runs), so different
        benchmarks can be compared side by side like a release leaderboard.
        """
        rows: list[dict[str, Any]] = []
        targets: dict[str, dict[str, Any]] = {}
        for listing in benchmarks.list():
            is_llm = "llm" in listing.target_kinds
            # 大模型评估 covers pure-LLM benchmarks plus the model-release
            # leaderboard suites (Terminal-Bench / SWE-sweep / OSWorld V2.1)
            # so the benchmark dataset list matches the official score table.
            model_suite = is_llm or listing.model_leaderboard
            if scope == "llm" and not model_suite:
                continue
            if scope == "agent" and is_llm:
                continue
            entries = _benchmark_entries(listing.id, listing)
            cells: dict[str, dict[str, Any]] = {}
            for entry in entries:
                score = entry.get("score")
                if score is None:
                    continue
                target = entry.get("target") if isinstance(entry.get("target"), dict) else {}
                if entry.get("source") == "official":
                    target_id = str(target.get("target_id") or "")
                    key = f"official:{target_id}"
                    official = entry.get("official") if isinstance(entry.get("official"), dict) else {}
                    detail = " · ".join(
                        str(part)
                        for part in (official.get("agent"), official.get("harness"))
                        if part
                    ) or "官方成绩"
                    column = {
                        "key": key,
                        "label": target.get("label") or target_id,
                        "detail": detail,
                        "kind": "official",
                        "target_id": target_id,
                        "agent_id": None,
                    }
                else:
                    kind = str(target.get("kind") or "opentalos")
                    target_id = str(target.get("target_id") or "")
                    agent_id = str(target.get("agent_id") or "")
                    key = f"{kind}:{target_id}:{agent_id}"
                    detail = {
                        "opentalos": "OpenTalos",
                        "external": "External Agent",
                        "llm": "纯大模型",
                    }.get(kind, kind)
                    column = {
                        "key": key,
                        "label": target.get("label") or target_id,
                        "detail": detail,
                        "kind": kind,
                        "target_id": target_id,
                        "agent_id": agent_id or None,
                    }
                targets.setdefault(key, column)
                cells[key] = {
                    "score": score,
                    "samples": entry.get("scored"),
                    "source": entry.get("source") or "runs",
                    "passed": entry.get("passed"),
                    "failed": entry.get("failed"),
                    "avg_latency_ms": entry.get("avg_latency_ms"),
                    "total_tokens": entry.get("total_tokens"),
                    "timeouts": entry.get("timeouts"),
                    "errors": entry.get("errors"),
                    "incorrect": entry.get("incorrect"),
                    "recorded": entry.get("recorded"),
                }
            rows.append(
                {
                    "id": listing.id,
                    "name": listing.name,
                    "category": listing.category,
                    "metric": listing.metric or "Pass rate",
                    "metric_unit": "%",
                    "score_rule": listing.score_rule,
                    "score_method": listing.score_method,
                    "target_kinds": listing.target_kinds,
                    "model_leaderboard": listing.model_leaderboard,
                    "installed": listing.installed,
                    "task_count": listing.task_count,
                    "cells": cells,
                }
            )

        def column_sort_key(item: tuple[str, dict[str, Any]]) -> tuple[float, str]:
            key, column = item
            values = [
                row["cells"][key]["score"]
                for row in rows
                if key in row["cells"]
                and isinstance(row["cells"][key].get("score"), (int, float))
            ]
            mean = -(sum(values) / len(values)) if values else 1e9
            return (mean, str(column.get("label") or ""))

        ordered_targets = [
            column for _key, column in sorted(targets.items(), key=column_sort_key)
        ]
        return {
            "scope": scope,
            "targets": ordered_targets,
            "benchmarks": rows,
        }

    @app.get("/benchmarks/{benchmark_id}/official-scores")
    async def list_official_scores(benchmark_id: str) -> dict[str, Any]:
        try:
            benchmarks.get(benchmark_id)
        except KeyError as error:
            raise HTTPException(404, "benchmark not found") from error
        return {
            "benchmark_id": benchmark_id,
            "scores": evaluation.store.list_official_scores(benchmark_id),
        }

    @app.post("/benchmarks/{benchmark_id}/official-scores", status_code=201)
    async def import_official_score(
        benchmark_id: str,
        request: OfficialScoreRequest,
    ) -> dict[str, Any]:
        """Record an official harness score for one benchmark target.

        The benchmark's own score rule aggregates per-task results (task ratio,
        SWE-sweep bug micro-average) or accepts an already-aggregated score
        with its sample count; the result feeds the same 分数 column as runs
        graded by this service.
        """
        try:
            listing = next(
                item for item in benchmarks.list() if item.id == benchmark_id
            )
        except StopIteration as error:
            raise HTTPException(404, "benchmark not found") from error
        try:
            computed = compute_official_score(
                rule=listing.score_rule,
                tasks=[task.model_dump() for task in request.tasks] or None,
                score=request.score,
                samples=request.samples,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        record = evaluation.store.save_official_score(
            benchmark_id=benchmark_id,
            target_id=request.target_id.strip(),
            target_label=(request.label or request.target_id).strip(),
            agent=request.agent,
            harness=request.harness,
            source=request.source,
            score=computed["score"],
            metric=listing.metric or "Pass rate",
            method=computed["method"],
            samples=computed["samples"],
            details=computed["details"],
        )
        return record

    @app.delete("/benchmarks/{benchmark_id}/official-scores/{target_id}")
    async def delete_official_score(benchmark_id: str, target_id: str) -> dict[str, Any]:
        try:
            benchmarks.get(benchmark_id)
        except KeyError as error:
            raise HTTPException(404, "benchmark not found") from error
        deleted = evaluation.store.delete_official_score(benchmark_id, target_id)
        if not deleted:
            raise HTTPException(404, "official score not found")
        return {"deleted": 1}

    @app.get("/benchmarks/{benchmark_id}/failures")
    async def benchmark_failures(
        benchmark_id: str,
        target_kind: str = Query(...),
        target_id: str = Query(...),
        agent_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        try:
            benchmarks.get(benchmark_id)
        except KeyError as error:
            raise HTTPException(404, "benchmark not found") from error
        runs = latest_target_runs(
            evaluation.store.list_benchmark_runs(benchmark_id),
            target_kind=target_kind,
            target_id=target_id,
            agent_id=agent_id,
        )
        failures = []
        for run in runs:
            report = run.get("result") if isinstance(run.get("result"), dict) else {}
            kind = classify_run(str(run.get("status") or ""), report)
            if kind in {"passed", "recorded"}:
                continue
            result = report.get("result") if isinstance(report.get("result"), dict) else {}
            reply_score = report.get("score") if isinstance(report.get("score"), dict) else {}
            tool_score = report.get("tool_score") if isinstance(report.get("tool_score"), dict) else {}
            final_score = report.get("final_state_score") if isinstance(report.get("final_state_score"), dict) else {}
            manifest = report.get("manifest") if isinstance(report.get("manifest"), dict) else {}
            latency_ms = result.get("latency_ms")
            reasons: list[str] = []
            if kind == "timeout":
                # Naming the failure mode keeps "too slow" out of the answer
                # quality numbers.
                budget = manifest.get("timeout_seconds")
                suffix = f"（预算 {budget:g}s）" if isinstance(budget, (int, float)) else ""
                reasons.append(
                    f"超时{suffix}："
                    + str(run.get("error") or result.get("error") or "未在预算内完成")
                )
            elif run.get("status") != "completed":
                reasons.append(str(run.get("error") or result.get("error") or "运行失败"))
            missing_expected = [str(item) for item in (reply_score.get("missing") or [])]
            if missing_expected and all(
                item.startswith("code:") for item in missing_expected
            ):
                reasons.append("生成的代码未通过官方测试")
            elif missing_expected:
                reasons.append("回复缺少：" + "、".join(missing_expected))
            if reply_score.get("forbidden"):
                reasons.append("回复包含禁止内容：" + "、".join(map(str, reply_score["forbidden"])))
            if tool_score.get("missing"):
                reasons.append("缺少工具调用：" + "、".join(map(str, tool_score["missing"])))
            if tool_score.get("max_calls_exceeded"):
                reasons.append("工具调用次数超限")
            if tool_score.get("max_failures_exceeded"):
                reasons.append("工具失败次数超限")
            if tool_score.get("verification_missing"):
                reasons.append("未使用工具查证答案")
            checks = final_score.get("checks") if isinstance(final_score.get("checks"), list) else []
            failed_checks = [item for item in checks if isinstance(item, dict) and not item.get("passed")]
            if failed_checks:
                reasons.append("终态断言失败：" + "、".join(str(item.get("target")) for item in failed_checks))
            if not reasons:
                reasons.append("评分未通过")
            prompt: str | None = None
            expected: str | None = None
            stored_task = evaluation.store.get_task(str(run["task_id"]))
            if stored_task is not None:
                try:
                    task = EvalTask.model_validate(stored_task["task"])
                except ValueError:
                    task = None
                if task is not None:
                    prompt = "\n\n".join(
                        turn.content for turn in task.turns if turn.content
                    ) or None
                    expectation = task.expected_answer
                    if expectation.mode == "code":
                        expected = (
                            f"通过官方测试（入口函数：{expectation.entry_point}）"
                        )
                    elif expectation.answer:
                        expected = expectation.answer
                    elif task.expected_reply.contains:
                        expected = "、".join(task.expected_reply.contains)
            failures.append(
                {
                    "task_id": run["task_id"],
                    "task_name": run.get("task_name"),
                    "prompt": prompt,
                    "expected": expected,
                    "status": run.get("status"),
                    "kind": kind,
                    "kind_label": failure_label(kind),
                    "timed_out": kind == "timeout",
                    "timeout_seconds": manifest.get("timeout_seconds"),
                    "error": run.get("error") or result.get("error"),
                    "reason": "；".join(reasons),
                    "reply": result.get("reply"),
                    "verification_missing": bool(tool_score.get("verification_missing")),
                    "latency_ms": latency_ms,
                    "ended_at": run.get("ended_at") or run.get("created_at"),
                }
            )
        return {
            "benchmark_id": benchmark_id,
            "failures": failures,
            "summary": _failure_summary(failures),
        }

    @app.delete("/benchmarks/{benchmark_id}/results")
    async def delete_benchmark_result(
        benchmark_id: str,
        target_kind: str = Query(...),
        target_id: str = Query(...),
        agent_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        try:
            benchmarks.get(benchmark_id)
        except KeyError as error:
            raise HTTPException(404, "benchmark not found") from error
        deleted = evaluation.store.delete_benchmark_target_runs(
            benchmark_id,
            target_kind=target_kind,
            target_id=target_id,
            agent_id=agent_id,
        )
        report_dir = evaluation.settings.data_dir / "reports"
        for run in deleted:
            path = run.get("report_path")
            if path:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass
        return {"deleted": len(deleted)}

    @app.post("/benchmarks/{benchmark_id}/import-dataset")
    async def download_benchmark_dataset(
        benchmark_id: str,
        force: bool = Query(default=False),
    ) -> dict[str, Any]:
        """Download the public dataset of one benchmark, not every benchmark.

        Downloading is independent from running an evaluation: check the local
        directory first and skip the download when a non-empty task set is
        already installed (pass ``force=1`` to re-download/refresh it).
        """
        try:
            spec = benchmarks.get(benchmark_id)
        except KeyError as error:
            raise HTTPException(404, "benchmark not found") from error
        source = dataset_source(benchmark_id)
        listing = next(
            (item for item in benchmarks.list() if item.id == benchmark_id),
            None,
        )
        if listing is not None and listing.installed and not force:
            return {
                "benchmark_id": benchmark_id,
                "dataset": (source.locator if source else None) or spec.source_url,
                "mode": source.mode if source else "scored",
                "task_count": listing.task_count,
                "splits": {},
                "note": source.note if source else spec.install_hint,
                "skipped": True,
                "message": (
                    f"本地已存在 {spec.name} 数据集（{listing.task_count} 题），"
                    "跳过下载；如需重新下载请使用“重新下载”。"
                ),
            }
        if source is None or source.locator is None:
            raise HTTPException(
                422,
                f"{spec.name} 没有可自动下载的公共数据源：{spec.install_hint}"
                f"（官方来源：{spec.source_url}）"
                + (f" 说明：{source.note}" if source else ""),
            )
        try:
            imported = await import_benchmark_dataset(
                benchmarks,
                benchmark_id,
                data_dir=evaluation.settings.data_dir,
            )
        except Exception as error:  # noqa: BLE001 - surface upstream/network errors
            raise HTTPException(502, f"{spec.name} 下载失败: {error}") from error
        return {
            "benchmark_id": imported.benchmark_id,
            "dataset": imported.dataset,
            "mode": imported.mode,
            "task_count": imported.task_count,
            "splits": imported.splits,
            "note": imported.note,
            "skipped": False,
        }

    @app.post("/benchmarks/{benchmark_id}/import-file")
    async def import_benchmark_file(benchmark_id: str, request: Request) -> dict[str, Any]:
        """Import a manually supplied dataset file (no network access needed).

        Accepts the benchmark's official data rows (JSON array, JSONL, or a
        datasets-server rows export) as well as normalized ``EvalTask`` JSONL.
        """
        try:
            spec = benchmarks.get(benchmark_id)
        except KeyError as error:
            raise HTTPException(404, "benchmark not found") from error
        body = await request.body()
        if not body or not body.strip():
            raise HTTPException(422, f"{spec.name} 导入失败: 上传的文件为空")
        if len(body) > 64 * 1024 * 1024:
            raise HTTPException(413, "数据集文件不能超过 64MB")
        try:
            count = import_benchmark_payload(benchmarks, benchmark_id, body)
        except ValueError as error:
            raise HTTPException(422, f"{spec.name} 导入失败: {error}") from error
        return {
            "benchmark_id": benchmark_id,
            "task_count": count,
            "mode": "file",
            "note": "已从手动导入的文件安装任务集。",
        }

    @app.post("/benchmarks/import-remote", status_code=201)
    async def import_remote_dataset_route(
        request: RemoteBenchmarkRequest,
    ) -> dict[str, Any]:
        """Create/refresh a custom LLM benchmark from HuggingFace or ModelScope."""
        try:
            return await import_remote_benchmark(
                benchmarks,
                source=request.source,
                dataset=request.dataset,
                name=request.name,
                benchmark_id=request.benchmark_id,
                config=request.config,
                split=request.split,
                question_field=request.question_field,
                answer_field=request.answer_field,
                choices_field=request.choices_field,
                limit=request.limit,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except httpx.HTTPError as error:
            raise HTTPException(502, f"远程数据集下载失败: {error}") from error

    @app.post("/benchmarks/gaia/import-text")
    async def import_gaia_text(split: str = Query(default="all")) -> dict[str, Any]:
        if split not in {"all", "validation", "test"}:
            raise HTTPException(422, "split must be all, validation, or test")
        try:
            counts = await import_gaia_text_tasks(benchmarks, split=split)
        except Exception as error:  # noqa: BLE001 - surface upstream/network errors
            raise HTTPException(502, f"GAIA import failed: {error}") from error
        return {
            "benchmark_id": "gaia",
            "task_count": sum(counts.values()),
            "splits": counts,
        }

    @app.post("/benchmarks/{benchmark_id}/runs", status_code=202)
    async def create_benchmark_runs(
        benchmark_id: str,
        request: BenchmarkRunRequest,
    ) -> dict[str, Any]:
        try:
            listing = next(
                item for item in benchmarks.list() if item.id == benchmark_id
            )
        except StopIteration as error:
            raise HTTPException(404, "benchmark not found") from error
        if not listing.installed:
            raise HTTPException(404, "benchmark task set is not installed")
        tasks = benchmarks.load_tasks(
            benchmark_id,
            limit=max(1, listing.task_count),
        )
        selected_ids = set(request.task_ids)
        if selected_ids:
            tasks = [task for task in tasks if task.id in selected_ids]
            missing = selected_ids - {task.id for task in tasks}
            if missing:
                raise HTTPException(
                    422,
                    f"unknown benchmark task ids: {', '.join(sorted(missing))}",
                )
        if not tasks:
            raise HTTPException(422, "benchmark has no runnable tasks")
        if not selected_ids:
            tasks = _sample_evenly(tasks, request.limit)
        targets = _deduplicate_targets(request.targets)
        samples = request.samples_per_task if listing.score_rule == "pass_at_k" else 1
        pass_k = request.pass_k or 1
        if pass_k > max(1, samples):
            raise HTTPException(422, f"pass_k ({pass_k}) 不能大于每题采样数 ({samples})")
        disallowed = [
            target for target in targets if target.kind not in listing.target_kinds
        ]
        if disallowed:
            allowed_label = "、".join(listing.target_kinds)
            raise HTTPException(
                422,
                f"{listing.name} 只支持 {allowed_label} 类型的目标；"
                f"收到：{', '.join(target.kind for target in disallowed)}",
            )
        if len(tasks) * len(targets) > 2000:
            raise HTTPException(
                422,
                f"{len(tasks)} tasks x {len(targets)} agents exceeds the 2000"
                " evaluation cap; reduce 评估数据量 or the number of agents",
            )
        # A fresh run replaces the target's previous runs for this benchmark:
        # historical tasks from an earlier sample size must not be merged with
        # the new batch, so every model is compared on the latest sample set.
        for target in targets:
            removed = evaluation.store.delete_benchmark_target_runs(
                benchmark_id,
                target_kind=target.kind,
                target_id=target.target_id,
                agent_id=target.agent_id,
                include_active=True,
            )
            for old_run in removed:
                old_path = old_run.get("report_path")
                if old_path:
                    try:
                        Path(old_path).unlink(missing_ok=True)
                    except OSError:
                        pass
        batch_id = uuid4().hex
        try:
            runs = [
                evaluation.create_run(
                    task,
                    target,
                    batch_id=batch_id,
                    trial_index=trial,
                    trial_total=samples,
                    pass_k=min(pass_k, max(1, samples)),
                )
                for target in targets
                for task in tasks
                for trial in range(samples)
            ]
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return {
            "benchmark_id": benchmark_id,
            "task_count": len(tasks),
            "target_count": len(targets),
            "sampling": "explicit" if selected_ids else "even",
            "samples_per_task": samples,
            "pass_k": min(pass_k, max(1, samples)),
            "runs": runs,
        }

    @app.post("/evaluation-runs", status_code=202)
    async def create_run(request: CreateEvaluationRunRequest) -> dict[str, Any]:
        task = request.task
        if task is None:
            stored = evaluation.store.get_task(str(request.task_id))
            if stored is None:
                raise HTTPException(404, "evaluation task not found")
            task = EvalTask.model_validate(stored["task"])
        try:
            return evaluation.create_run(task, request.target)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/evaluation-tasks", status_code=201)
    async def create_task(task: EvalTask) -> dict[str, Any]:
        try:
            return evaluation.store.create_task(task)
        except sqlite3.IntegrityError as error:
            raise HTTPException(409, "evaluation task already exists") from error

    @app.get("/evaluation-tasks")
    async def list_tasks() -> dict[str, Any]:
        return {"tasks": evaluation.store.list_tasks()}

    @app.get("/evaluation-tasks/{task_id}")
    async def get_task(task_id: str) -> dict[str, Any]:
        task = evaluation.store.get_task(task_id)
        if task is None:
            raise HTTPException(404, "evaluation task not found")
        return task

    @app.delete("/evaluation-tasks/{task_id}", status_code=204)
    async def delete_task(task_id: str) -> None:
        if not evaluation.store.delete_task(task_id):
            raise HTTPException(404, "evaluation task not found")

    @app.get("/evaluation-runs")
    async def list_runs(
        limit: int = Query(default=50, ge=1, le=200),
        active: bool = Query(default=False),
    ) -> dict[str, Any]:
        if active:
            return {"runs": evaluation.store.list_active_runs()}
        return {"runs": evaluation.store.list_runs(limit=limit)}

    @app.get("/evaluation-runs/{run_id}")
    async def get_run(run_id: str) -> dict[str, Any]:
        run = evaluation.store.get_run(run_id)
        if run is None:
            raise HTTPException(404, "evaluation run not found")
        return run

    @app.get("/evaluation-runs/{run_id}/report")
    async def get_report(run_id: str) -> EvalRun:
        run = evaluation.store.get_run(run_id)
        if run is None:
            raise HTTPException(404, "evaluation run not found")
        if run.get("result") is None:
            raise HTTPException(409, "evaluation run has no completed report")
        return EvalRun.model_validate(run["result"])

    return app


def _sample_evenly(tasks: list[EvalTask], limit: int) -> list[EvalTask]:
    """Pick ``limit`` tasks spread evenly across the whole set.

    Taking the first N rows is biased: benchmark files are grouped (MMLU's
    first 20 rows are all ``abstract_algebra``), so a 20-task preview measured
    one subject instead of the suite. Evenly spaced indices keep a small sample
    representative and deterministic.
    """
    total = len(tasks)
    if limit >= total:
        return list(tasks)
    if limit <= 0:
        return []
    step = total / limit
    indices = sorted({min(total - 1, int((index + 0.5) * step)) for index in range(limit)})
    return [tasks[index] for index in indices]


def _deduplicate_targets(
    targets: list[EvaluationTarget],
) -> list[EvaluationTarget]:
    unique: dict[tuple[str, str, str], EvaluationTarget] = {}
    for target in targets:
        unique.setdefault(
            (target.kind, target.target_id, target.agent_id or ""),
            target,
        )
    return list(unique.values())


def _failure_summary(failures: list[dict[str, Any]]) -> dict[str, Any]:
    """Split failures by mode so latency and capability never get mixed up."""
    counts = {"timeout": 0, "error": 0, "incorrect": 0}
    for failure in failures:
        kind = str(failure.get("kind") or "")
        if kind in counts:
            counts[kind] += 1
    latencies = [
        int(failure["latency_ms"])
        for failure in failures
        if isinstance(failure.get("latency_ms"), (int, float))
    ]
    return {
        "total": len(failures),
        "timeouts": counts["timeout"],
        "errors": counts["error"],
        "incorrect": counts["incorrect"],
        "unverified": sum(
            1 for failure in failures if failure.get("verification_missing")
        ),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0.0,
    }


app = create_app()
