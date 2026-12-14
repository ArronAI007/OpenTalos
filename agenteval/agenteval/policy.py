"""Shared evaluation policy: timeouts, answer verification and failure labels.

Three concerns live here so that the importer, the runners, the service and the
leaderboard all agree on the same rules:

* how long a task may run (GAIA levels need progressively more time),
* whether the prompt must demand tool-verified answers,
* how a failed run is classified (``timeout`` / ``error`` / ``incorrect``) so
  that "too slow" is never reported as "wrong".
"""

from __future__ import annotations

import os
import re
from typing import Any, Literal

MAX_TIMEOUT_SECONDS = 3600.0
DEFAULT_TIMEOUT_SECONDS = 120.0

# GAIA level 1 questions are a single lookup, level 2 needs a few hops and
# level 3 is long-horizon research. A single flat budget made level 2/3 fail on
# the clock rather than on ability.
GAIA_LEVEL_TIMEOUTS: dict[str, float] = {
    "1": 300.0,
    "2": 600.0,
    "3": 900.0,
}

VERIFY_TOOLS_DIRECTIVE = (
    "Verification requirement: before you answer, confirm the fact with at "
    "least one tool call (web search, page fetch, file read or shell). For "
    "numeric or short factual answers, cite the value exactly as the source "
    "states it and do not answer from memory."
)

FailureKind = Literal["passed", "timeout", "error", "incorrect", "recorded"]

FAILURE_KIND_LABELS: dict[str, str] = {
    "timeout": "超时",
    "error": "运行错误",
    "incorrect": "答错",
    "recorded": "仅记录",
}

_TIMEOUT_ERROR = re.compile(r"exceeded\s+\d+(?:\.\d+)?\s*s\b", re.IGNORECASE)
_TRUTHY = {"1", "true", "yes", "on"}


def _metadata(task: Any) -> dict[str, Any]:
    metadata = getattr(task, "metadata", None)
    return metadata if isinstance(metadata, dict) else {}


def is_gaia(task: Any) -> bool:
    metadata = _metadata(task)
    return metadata.get("benchmark_id") == "gaia" or str(
        metadata.get("source") or ""
    ).startswith("hf:gaia")


def gaia_level(task: Any) -> str | None:
    if not is_gaia(task):
        return None
    level = str(_metadata(task).get("level") or "").strip()
    return level or None


def configured_timeout_seconds(task: Any) -> float:
    value = getattr(task, "timeout_seconds", None)
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_SECONDS
    return seconds if seconds > 0 else DEFAULT_TIMEOUT_SECONDS


def gaia_level_timeout(task: Any) -> float | None:
    level = gaia_level(task)
    if level is None:
        return None
    return GAIA_LEVEL_TIMEOUTS.get(level)


def task_timeout_seconds(task: Any) -> float:
    """Task budget, raised to the GAIA level floor when the import was too tight."""
    configured = configured_timeout_seconds(task)
    level_timeout = gaia_level_timeout(task)
    if level_timeout is None:
        return configured
    return max(configured, level_timeout)


def resolve_timeout_seconds(task: Any, target: Any = None) -> float:
    """Per-target override wins, then the (level-aware) task budget."""
    override = getattr(target, "timeout_seconds", None) if target is not None else None
    try:
        seconds = float(override) if override else 0.0
    except (TypeError, ValueError):
        seconds = 0.0
    if seconds > 0:
        return min(seconds, MAX_TIMEOUT_SECONDS)
    return min(task_timeout_seconds(task), MAX_TIMEOUT_SECONDS)


def scoring_mode(task: Any) -> str:
    """``record`` means the benchmark grades with its own harness, not ours."""
    return str(_metadata(task).get("scoring_mode") or "auto").strip() or "auto"


def is_record_task(task: Any) -> bool:
    return scoring_mode(task) == "record"


def report_record(report: Any) -> bool:
    if not isinstance(report, dict):
        return False
    manifest = report.get("manifest")
    return isinstance(manifest, dict) and manifest.get("scoring_mode") == "record"


def answer_policy(task: Any) -> str | None:
    policy = str(_metadata(task).get("answer_policy") or "").strip()
    if policy:
        return policy
    # GAIA level 1 answers are single facts; guessing beats looking unless the
    # prompt forces a lookup, so the level is graded on verified answers.
    if is_gaia(task) and gaia_level(task) == "1":
        return "verify-with-tools"
    return None


def prompt_directive(task: Any) -> str | None:
    if answer_policy(task) == "verify-with-tools":
        return VERIFY_TOOLS_DIRECTIVE
    return None


def tool_evidence_required(task: Any) -> bool:
    """Opt-in hard requirement; ``AGENTEVAL_REQUIRE_TOOL_EVIDENCE=1`` enables it."""
    if os.environ.get("AGENTEVAL_REQUIRE_TOOL_EVIDENCE", "").strip().lower() not in _TRUTHY:
        return False
    return answer_policy(task) == "verify-with-tools"


def timed_out_result(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("timed_out"):
        return True
    turns = result.get("turns")
    if isinstance(turns, list) and any(
        isinstance(turn, dict) and turn.get("timed_out") for turn in turns
    ):
        return True
    return bool(_TIMEOUT_ERROR.search(str(result.get("error") or "")))


def report_timed_out(report: Any) -> bool:
    if not isinstance(report, dict):
        return False
    return timed_out_result(report.get("result"))


def report_passed(status: str, report: Any) -> bool:
    if status != "completed" or not isinstance(report, dict):
        return False
    if report_record(report):
        # Execution-type benchmark: only its own harness may call this a pass.
        return False
    return all(
        isinstance(report.get(key), dict) and bool(report[key].get("passed"))
        for key in ("score", "tool_score", "final_state_score")
    )


def classify_run(status: str, report: Any) -> FailureKind:
    if report_passed(status, report):
        return "passed"
    if report_timed_out(report):
        return "timeout"
    if status != "completed":
        return "error"
    if report_record(report):
        # Execution-type benchmark: the run happened, its verdict needs the
        # official harness, so it is neither a pass nor a failure here.
        return "recorded"
    result = report.get("result") if isinstance(report, dict) else None
    if isinstance(result, dict) and str(result.get("status") or "completed") != "completed":
        # The run slot finished but the target itself failed (crash, HTTP
        # error, missing API key): that is an error, not a wrong answer.
        return "error"
    # The run finished inside its budget but the answer did not satisfy the
    # task: this is a capability failure, not a latency failure.
    return "incorrect"


def failure_label(kind: FailureKind) -> str:
    return FAILURE_KIND_LABELS.get(str(kind), "失败")
