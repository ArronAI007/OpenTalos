"""Run one deterministic evaluation task and persist its report."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .client import OpenTalosClient
from .domain import (
    EvalRun,
    EvalRunManifest,
    EvalTask,
    ReplyScore,
    UnsupportedTaskError,
    now,
)


class EvalRunner:
    def __init__(self, client: OpenTalosClient) -> None:
        self.client = client

    async def run(self, task: EvalTask) -> EvalRun:
        if len(task.turns) != 1:
            raise UnsupportedTaskError(
                "the first evaluation slice supports exactly one turn"
            )
        manifest = EvalRunManifest(
            task_id=task.id,
            task_name=task.name,
            task_schema_version=task.schema_version,
            base_url=self.client.base_url,
            agent_id=task.agent_id,
            model_name=await self.client.model_name(),
        )
        result = await self.client.run_turn(
            task.turns[0].content,
            agent_id=task.agent_id,
            timeout_seconds=task.timeout_seconds,
        )
        manifest.ended_at = now()
        return EvalRun(
            manifest=manifest,
            result=result,
            score=score_reply(
                result.reply,
                task,
                completed=result.status == "completed",
            ),
        )


def score_reply(reply: str | None, task: EvalTask, *, completed: bool) -> ReplyScore:
    if not completed or reply is None:
        return ReplyScore(passed=False)
    expectation = task.expected_reply
    candidate = reply if expectation.case_sensitive else reply.casefold()
    missing = [
        term
        for term in expectation.contains
        if (term if expectation.case_sensitive else term.casefold()) not in candidate
    ]
    forbidden = [
        term
        for term in expectation.not_contains
        if (term if expectation.case_sensitive else term.casefold()) in candidate
    ]
    return ReplyScore(
        passed=not missing and not forbidden,
        missing=missing,
        forbidden=forbidden,
    )


def write_report(run: EvalRun, output_dir: Path | str) -> Path:
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"run-{run.manifest.run_id}.json"
    payload = json.dumps(
        run.model_dump(mode="json"),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    _atomic_write(path, payload)
    _atomic_write(directory / "latest.json", payload)
    return path


def load_report(path: Path | str) -> EvalRun:
    return EvalRun.model_validate_json(Path(path).read_text(encoding="utf-8"))


def _atomic_write(path: Path, payload: str) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(payload + "\n", encoding="utf-8")
    os.replace(temporary, path)
