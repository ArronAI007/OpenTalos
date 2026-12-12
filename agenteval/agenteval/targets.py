"""Built-in Agent target catalog for evaluation."""

from __future__ import annotations

import json
import os
import shlex
import shutil
from pathlib import Path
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
    if target_id == "pi":
        args = _pi_model_args()
        return [path, "-p", *args, "{prompt}"]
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


def _pi_model_args() -> list[str]:
    """Prefer Pi's configured DeepSeek provider over whatever model is default.

    Pi's default model may be an OpenAI account with exhausted credits; the
    evaluation machine already has a DeepSeek provider configured, and using
    it keeps Pi on the same model family as the other targets.
    """
    root = Path(os.environ.get("PI_CODING_AGENT_DIR", "~/.pi/agent")).expanduser()
    path = root / "models.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    providers = payload.get("providers") if isinstance(payload, dict) else None
    if not isinstance(providers, dict):
        return []
    for provider_id, provider in providers.items():
        if not isinstance(provider, dict):
            continue
        base_url = str(provider.get("baseUrl") or "").lower()
        models = provider.get("models") if isinstance(provider.get("models"), list) else []
        if "deepseek" not in provider_id.lower() and "deepseek" not in base_url:
            continue
        model_ids = [
            str(model.get("id"))
            for model in models
            if isinstance(model, dict) and model.get("id")
        ]
        if not model_ids:
            continue
        model_id = "deepseek-flash" if "deepseek-flash" in model_ids else model_ids[0]
        return ["--provider", str(provider_id), "--model", model_id]
    return []


def _preset_timeout(target_id: str) -> float | None:
    """Optional per-preset budget, e.g. ``AGENTEVAL_EXTERNAL_PI_TIMEOUT=900``.

    Unset means "use the task budget (level-aware for GAIA)", so a slow CLI
    agent is never compared against a hard-coded guess about its speed.
    """
    env_name = f"AGENTEVAL_EXTERNAL_{target_id.upper().replace('-', '_')}_TIMEOUT"
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        return None
    return seconds if 0 < seconds <= 3600 else None


def target_catalog() -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = [
        {
            "kind": "opentalos",
            "target_id": "opentalos",
            "label": "OpenTalos",
            "available": True,
            "command": None,
            "agent_id": None,
            "env_name": None,
            "timeout_seconds": None,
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
                "timeout_seconds": _preset_timeout(target_id),
            }
        )
    return targets
