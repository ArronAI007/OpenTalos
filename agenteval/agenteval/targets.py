"""Built-in Agent target catalog for evaluation."""

from __future__ import annotations

import os
import shlex
from typing import Any


_EXTERNAL_PRESETS = (
    ("codex", "Codex", "AGENTEVAL_EXTERNAL_CODEX_COMMAND"),
    ("claude-code", "Claude Code", "AGENTEVAL_EXTERNAL_CLAUDE_COMMAND"),
    ("pi", "Pi", "AGENTEVAL_EXTERNAL_PI_COMMAND"),
    ("dsh", "dsh", "AGENTEVAL_EXTERNAL_DSH_COMMAND"),
    ("custom", "自定义外部 Agent", "AGENTEVAL_EXTERNAL_AGENT_COMMAND"),
)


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
        targets.append(
            {
                "kind": "external",
                "target_id": target_id,
                "label": label,
                "available": bool(raw),
                "command": shlex.split(raw) if raw else None,
                "env_name": env_name,
                "agent_id": target_id,
            }
        )
    return targets
