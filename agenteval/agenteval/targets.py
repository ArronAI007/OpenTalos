"""Built-in Agent target catalog for evaluation."""

from __future__ import annotations

import os
import shlex
import shutil
from typing import Any


_EXTERNAL_PRESETS = (
    ("codex", "Codex", "AGENTEVAL_EXTERNAL_CODEX_COMMAND"),
    ("claude-code", "Claude Code", "AGENTEVAL_EXTERNAL_CLAUDE_COMMAND"),
    ("pi", "Pi", "AGENTEVAL_EXTERNAL_PI_COMMAND"),
    ("dsh", "dsh", "AGENTEVAL_EXTERNAL_DSH_COMMAND"),
    ("custom", "自定义外部 Agent", "AGENTEVAL_EXTERNAL_AGENT_COMMAND"),
)

_AUTO_EXECUTABLES = {
    "codex": "codex",
    "claude-code": "claude",
    "pi": "pi",
}


def _auto_command(target_id: str) -> list[str] | None:
    """Use installed Agent CLIs when the operator has not set an env command."""
    executable = _AUTO_EXECUTABLES.get(target_id)
    if not executable:
        return None
    path = shutil.which(executable)
    if not path:
        return None
    if target_id == "codex":
        # Capture only Codex's final message; the TUI/banner output is noise
        # for the evaluation reply scorer.
        quoted = shlex.quote(path)
        script = (
            "tmp=$(mktemp); "
            f"{quoted} exec --skip-git-repo-check --sandbox workspace-write "
            '-c approval_policy=never --output-last-message "$tmp" "$1" '
            '>/dev/null 2>&1; status=$?; cat "$tmp" 2>/dev/null; '
            'rm -f "$tmp"; exit $status'
        )
        return ["sh", "-c", script, "codex-eval", "{prompt}"]
    return [path, "-p", "{prompt}"]


def target_catalog() -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = [
        {
            "kind": "opentalos",
            "target_id": "opentalos",
            "label": "OpenTalos",
            "available": True,
            "command": None,
            "agent_id": None,
        }
    ]
    for target_id, label, env_name in _EXTERNAL_PRESETS:
        raw = os.environ.get(env_name, "").strip()
        command = shlex.split(raw) if raw else _auto_command(target_id)
        targets.append(
            {
                "kind": "external",
                "target_id": target_id,
                "label": label,
                "available": bool(command),
                "command": command,
                "env_name": env_name,
                "agent_id": target_id,
            }
        )
    return targets
