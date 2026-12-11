"""Run an external Agent process through the shared evaluation protocol."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Sequence
from pathlib import Path
from uuid import uuid4

from .domain import (
    AgentTurnResult,
    EvalRun,
    EvalTask,
    EvaluationTarget,
    TurnResult,
)
from .runner import run_evaluation_task
from .workspace import Workspace


class ExternalAgentRunner:
    def __init__(self, target: EvaluationTarget) -> None:
        if target.kind != "external":
            raise ValueError("ExternalAgentRunner requires an external target")
        self.target = target

    async def run(self, task: EvalTask) -> EvalRun:
        async def execute(
            workspace: Workspace,
            turns: Sequence[str],
            timeout_seconds: float,
        ) -> AgentTurnResult:
            return await self._execute(
                workspace,
                turns,
                timeout_seconds=timeout_seconds,
            )

        return await run_evaluation_task(
            task,
            execute,
            adapter="external-process-v1",
            base_url=f"external://{self.target.target_id}",
            target=self.target,
            model_name=self.target.label or self.target.target_id,
        )

    async def _execute(
        self,
        workspace: Workspace,
        turns: Sequence[str],
        *,
        timeout_seconds: float,
    ) -> AgentTurnResult:
        started = time.monotonic()
        prompt = _render_prompt(turns)
        command = _render_command(
            self.target.command or [],
            prompt=prompt,
            workspace=workspace.root,
        )
        uses_prompt_argument = any(
            "{prompt}" in part for part in self.target.command or []
        )
        environment = {
            **os.environ,
            **self.target.env,
            "OPENTALOS_EVAL_PROMPT": prompt,
            "OPENTALOS_EVAL_TASK_WORKSPACE": str(workspace.root),
            "OPENTALOS_EVAL_TARGET_ID": self.target.target_id,
        }
        process: asyncio.subprocess.Process | None = None
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=workspace.root,
                env=environment,
                stdin=asyncio.subprocess.DEVNULL if uses_prompt_argument else asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                process.communicate(
                    None if uses_prompt_argument else prompt.encode("utf-8")
                ),
                timeout=timeout_seconds,
            )
        except TimeoutError:
            if process is not None and process.returncode is None:
                process.kill()
                await process.wait()
            return AgentTurnResult(
                task_id="",
                session_id=f"external:{self.target.target_id}:{uuid4().hex}",
                status="failed",
                latency_ms=_elapsed_ms(started),
                error=f"external Agent exceeded {timeout_seconds:g}s",
            )
        except OSError as error:
            return AgentTurnResult(
                task_id="",
                session_id=f"external:{self.target.target_id}:{uuid4().hex}",
                status="failed",
                latency_ms=_elapsed_ms(started),
                error=f"could not start external Agent: {error}",
            )

        stdout = stdout_bytes.decode("utf-8", errors="replace").strip()
        stderr = stderr_bytes.decode("utf-8", errors="replace").strip()
        assert process is not None
        completed = process.returncode == 0
        reply = stdout or (
            "external Agent completed successfully."
            if completed
            else None
        )
        error = None
        if not completed:
            error = stderr or f"external Agent exited with {process.returncode}"
        return AgentTurnResult(
            task_id="",
            session_id=f"external:{self.target.target_id}:{uuid4().hex}",
            reply=reply,
            status="completed" if completed else "failed",
            latency_ms=_elapsed_ms(started),
            turns=[
                TurnResult(
                    index=0,
                    instruction=prompt,
                    reply=reply,
                    status="completed" if completed else "failed",
                    latency_ms=_elapsed_ms(started),
                    error=error,
                )
            ],
            error=error,
        )


def _render_prompt(turns: Sequence[str]) -> str:
    if len(turns) == 1:
        return turns[0]
    sections = []
    for index, turn in enumerate(turns, start=1):
        sections.append(f"Turn {index}:\n{turn}")
    return "\n\n".join(sections)


def _render_command(
    command: Sequence[str],
    *,
    prompt: str,
    workspace: Path,
) -> list[str]:
    return [
        part.replace("{prompt}", prompt).replace("{workspace}", str(workspace))
        for part in command
    ]


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
