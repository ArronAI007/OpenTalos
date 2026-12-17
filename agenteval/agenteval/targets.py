"""Built-in target catalog for evaluation: Agent CLIs and pure LLM models."""

from __future__ import annotations

import ipaddress
import json
import os
import shlex
import shutil
import time
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

import httpx

from .domain import EvaluationTarget


class LlmConfigError(ValueError):
    """Raised when an LLM target cannot be resolved to a usable endpoint."""


LLM_DEFAULT_BASE_URLS: dict[str, str] = {
    "openai-compatible": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
}

_LLM_PROVIDER_KEY_ENVS: dict[str, str] = {
    "openai-compatible": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
}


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


def _preset_timeout(
    target_id: str,
    overrides: Mapping[str, float] | None = None,
) -> float | None:
    """Optional per-preset budget, e.g. ``AGENTEVAL_EXTERNAL_PI_TIMEOUT=900``.

    Unset means "use the task budget (level-aware for GAIA)", so a slow CLI
    agent is never compared against a hard-coded guess about its speed.
    Saved UI overrides apply when no explicit environment override is set.
    """
    env_name = f"AGENTEVAL_EXTERNAL_{target_id.upper().replace('-', '_')}_TIMEOUT"
    raw = os.environ.get(env_name, "").strip()
    if raw:
        try:
            seconds = float(raw)
        except ValueError:
            seconds = 0.0
        if 0 < seconds <= 3600:
            return seconds
    if overrides and target_id in overrides:
        try:
            seconds = float(overrides[target_id])
        except (TypeError, ValueError):
            return None
        if 0 < seconds <= 3600:
            return seconds
    return None


def target_catalog(
    timeout_overrides: Mapping[str, float] | None = None,
) -> list[dict[str, Any]]:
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
                "timeout_seconds": _preset_timeout(target_id, timeout_overrides),
            }
        )
    targets.extend(llm_target_presets())
    return targets


# ---------------------------------------------------------------------------
# Pure-LLM targets
# ---------------------------------------------------------------------------


def dotenv_lookup(name: str) -> str | None:
    """Read one key from a repo/cwd ``.env`` when the process env lacks it.

    The eval service is spawned by ``scripts/start.sh`` / the desktop shell,
    which do not export ``MODEL_*``; the API loads ``.env`` itself. Reading it
    here keeps the pre-configured application model usable as an LLM target
    without duplicating secrets into the service environment.
    """
    repo_root = Path(__file__).resolve().parents[2]
    candidates: list[Path] = []
    resource = os.environ.get("OPENTALOS_RESOURCE_ROOT", "").strip()
    if resource:
        candidates.append(Path(resource) / ".env")
    candidates.extend((Path.cwd() / ".env", repo_root / ".env"))
    for path in candidates:
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            if stripped.startswith("export "):
                stripped = stripped[len("export ") :].strip()
            key, _, raw = stripped.partition("=")
            if key.strip() != name:
                continue
            value = raw.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"\"", "'"}:
                value = value[1:-1]
            elif " #" in value:
                value = value.split(" #", 1)[0].strip()
            return value or None
    return None


def env_lookup(name: str, env: Mapping[str, str] | None = None) -> str:
    if env is not None:
        return str(env.get(name) or "").strip()
    value = os.environ.get(name)
    if value is not None and value.strip():
        return value.strip()
    return (dotenv_lookup(name) or "").strip()


def resolve_api_key(
    target: EvaluationTarget,
    *,
    env: Mapping[str, str] | None = None,
) -> tuple[str | None, str]:
    """Return ``(key, env_name)`` for an LLM target; key is None when unset."""
    provider = target.provider or "openai-compatible"
    names: list[str] = []
    if target.api_key_env:
        # An explicit env name is a contract: look only there, so a caller
        # asking for a specific key never silently borrows another one.
        names.append(target.api_key_env.strip())
    else:
        names.append(_LLM_PROVIDER_KEY_ENVS.get(provider, "MODEL_API_KEY"))
        names.append("MODEL_API_KEY")
    seen: set[str] = set()
    for name in names:
        if not name or name in seen:
            continue
        seen.add(name)
        value = env_lookup(name, env)
        if value:
            return value, name
    return None, names[0]


def _llm_preset(
    *,
    target_id: str,
    label: str,
    provider: str,
    model: str,
    base_url: str | None,
    api_key_env: str | None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    system_prompt: str | None = None,
    env: Mapping[str, str] | None = None,
    extra_note: str | None = None,
) -> dict[str, Any]:
    resolved_provider = provider if provider in LLM_DEFAULT_BASE_URLS else "openai-compatible"
    probe = EvaluationTarget(
        kind="llm",
        target_id=target_id,
        label=label,
        provider=resolved_provider,  # type: ignore[arg-type]
        model=model or "unconfigured",
        base_url=base_url,
        api_key_env=api_key_env,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    key, _ = resolve_api_key(probe, env=env)
    available = bool(model.strip()) and bool(key) and extra_note is None
    return {
        "kind": "llm",
        "target_id": target_id,
        "label": label,
        "available": available,
        "command": None,
        "agent_id": None,
        "env_name": None,
        "timeout_seconds": None,
        "provider": resolved_provider,
        "model": model,
        "base_url": base_url,
        "api_key_env": api_key_env,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "system_prompt": system_prompt,
        "reason": extra_note,
    }


def _http_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 2.0,
) -> Any | None:
    """Small GET-JSON helper used to discover local services (gateway/API)."""
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(url, headers=headers or {})
            if response.status_code >= 400:
                return None
            return response.json()
    except Exception:  # noqa: BLE001 - discovery must never break the catalog
        return None


_GATEWAY_CACHE_TTL = 30.0
_gateway_cache: dict[tuple[str, str], tuple[float, list[str]]] = {}
_active_model_cache: dict[str, tuple[float, str]] = {}


def _gateway_models(gateway_url: str, token: str) -> list[str]:
    """Models served by the local OpenAI-compatible gateway (cached briefly)."""
    key = (gateway_url, token)
    cached = _gateway_cache.get(key)
    now = time.monotonic()
    if cached is not None and now - cached[0] < _GATEWAY_CACHE_TTL:
        return cached[1]
    payload = _http_json(
        f"{gateway_url}/models",
        headers={"Authorization": f"Bearer {token}"},
    )
    models: list[str] = []
    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or "").strip()
            protocol = str(item.get("protocol") or "openai-chat")
            if model_id and protocol in {"", "openai-chat"}:
                models.append(model_id)
    _gateway_cache[key] = (now, models)
    return models


def _active_model_name(api_url: str) -> str:
    if not api_url:
        return ""
    cached = _active_model_cache.get(api_url)
    now = time.monotonic()
    if cached is not None and now - cached[0] < _GATEWAY_CACHE_TTL:
        return cached[1]
    payload = _http_json(f"{api_url.rstrip('/')}/api/config")
    name = ""
    if isinstance(payload, dict):
        name = str(payload.get("model_name") or "").strip()
    _active_model_cache[api_url] = (now, name)
    return name


def _gateway_presets(env: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """App-configured models discovered through the local gateway.

    Packaged builds have no ``.env``: the model lives in the control plane and
    is reached through the local OpenAI-compatible gateway. The active chat
    model becomes ``app-model``; the other enabled models become selectable
    presets so a benchmark can compare them side by side.
    """
    gateway_url = env_lookup("OPENTALOS_GATEWAY_URL", env).rstrip("/")
    if not gateway_url:
        return []
    token = env_lookup("OPENTALOS_GATEWAY_LOCAL_TOKEN", env) or "opentalos-local"
    models = _gateway_models(gateway_url, token)
    if not models:
        return []
    active = _active_model_name(env_lookup("OPENTALOS_BASE_URL", env))

    def short_name(model_id: str) -> str:
        return model_id.rsplit("/", 1)[-1]

    active_id = next(
        (
            model_id
            for model_id in models
            if active and (model_id == active or model_id.endswith(f"/{active}"))
        ),
        models[0],
    )
    presets = [
        _llm_preset(
            target_id="app-model",
            label=f"{short_name(active_id)} · 应用当前模型",
            provider="openai-compatible",
            model=active_id,
            base_url=gateway_url,
            api_key_env="OPENTALOS_GATEWAY_LOCAL_TOKEN",
            env=env,
        )
    ]
    for model_id in models:
        if model_id == active_id:
            continue
        presets.append(
            _llm_preset(
                target_id=f"gateway:{model_id}",
                label=f"{short_name(model_id)} · 应用已配置模型",
                provider="openai-compatible",
                model=model_id,
                base_url=gateway_url,
                api_key_env="OPENTALOS_GATEWAY_LOCAL_TOKEN",
                env=env,
            )
        )
    return presets


def llm_target_presets(env: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """LLM targets the operator configured: the app model + AGENTEVAL_LLM_TARGETS."""
    presets: list[dict[str, Any]] = []
    provider_raw = env_lookup("MODEL_PROVIDER", env).lower()
    model = env_lookup("MODEL_NAME", env)
    base_url = env_lookup("MODEL_BASE_URL", env) or None
    provider = "anthropic" if provider_raw == "anthropic" else "openai-compatible"
    raw_temperature = env_lookup("MODEL_TEMPERATURE", env)
    try:
        temperature: float | None = (
            float(raw_temperature) if raw_temperature else None
        )
    except ValueError:
        temperature = None
    note: str | None = None
    if provider_raw == "mock":
        note = "MODEL_PROVIDER=mock 不是真实模型端点，不能用于纯大模型评测"
    elif not model:
        note = "未配置 MODEL_NAME"
    label = f"{model} · 应用当前模型" if model else "应用当前模型（未配置）"
    app_model = _llm_preset(
        target_id="app-model",
        label=label,
        provider=provider,
        model=model,
        base_url=base_url,
        api_key_env="MODEL_API_KEY",
        temperature=temperature,
        env=env,
        extra_note=note,
    )
    if not app_model["available"]:
        # Packaged builds configure the model in the control plane; discover
        # it through the local gateway instead of env/.env.
        gateway_presets = _gateway_presets(env)
        if gateway_presets:
            presets.extend(gateway_presets)
        else:
            presets.append(app_model)
    else:
        presets.append(app_model)
    raw = env_lookup("AGENTEVAL_LLM_TARGETS", env)
    if raw:
        try:
            configured = json.loads(raw)
        except ValueError:
            configured = []
        if isinstance(configured, list):
            for item in configured:
                if not isinstance(item, dict):
                    continue
                target_id = str(item.get("target_id") or "").strip()
                model = str(item.get("model") or "").strip()
                if not target_id or not model:
                    continue
                temperature = item.get("temperature")
                max_tokens = item.get("max_tokens")
                presets.append(
                    _llm_preset(
                        target_id=target_id,
                        label=str(item.get("label") or f"{model} · {target_id}"),
                        provider=str(item.get("provider") or "openai-compatible"),
                        model=model,
                        base_url=str(item.get("base_url") or "").strip() or None,
                        api_key_env=str(item.get("api_key_env") or "").strip() or None,
                        temperature=float(temperature) if isinstance(temperature, (int, float)) else None,
                        max_tokens=int(max_tokens) if isinstance(max_tokens, int) else None,
                        system_prompt=str(item.get("system_prompt") or "").strip() or None,
                        env=env,
                    )
                )
    return presets


def _allowed_llm_hosts() -> set[str]:
    raw = env_lookup("AGENTEVAL_LLM_ALLOWED_HOSTS")
    return {
        part.strip().lower()
        for part in raw.split(",")
        if part.strip()
    }


def _ensure_safe_llm_base_url(url: str) -> None:
    """Reject request-supplied endpoints on loopback/private networks (SSRF)."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise LlmConfigError(f"模型端点必须是 http(s) URL：{url}")
    host = parsed.hostname.lower()
    if host in _allowed_llm_hosts():
        return
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal")):
        raise LlmConfigError(
            f"模型端点 {host} 是本机/内网地址；如需评测本机服务，把它加进 "
            "AGENTEVAL_LLM_ALLOWED_HOSTS，或用 AGENTEVAL_LLM_TARGETS 预配置。"
        )
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return
    if address.is_loopback or address.is_private or address.is_link_local:
        raise LlmConfigError(
            f"模型端点 {host} 是内网/回环地址；如需评测本机服务，把它加进 "
            "AGENTEVAL_LLM_ALLOWED_HOSTS，或用 AGENTEVAL_LLM_TARGETS 预配置。"
        )


def resolve_llm_target(
    target: EvaluationTarget,
    *,
    env: Mapping[str, str] | None = None,
) -> EvaluationTarget:
    """Resolve an LLM target into the connection config actually used.

    A preset ``target_id`` always comes from the operator's environment, never
    from the request body; an ad-hoc target must pass the endpoint safety check.
    """
    if target.kind != "llm":
        return target
    for preset in llm_target_presets(env):
        if preset["target_id"] != target.target_id:
            continue
        if not preset["available"]:
            reason = preset.get("reason") or (
                f"缺少 API Key：请设置环境变量 {preset.get('api_key_env') or 'MODEL_API_KEY'}"
            )
            raise LlmConfigError(f"大模型目标 {preset['label']} 不可用：{reason}")
        return EvaluationTarget(
            kind="llm",
            target_id=preset["target_id"],
            label=target.label or preset["label"],
            timeout_seconds=target.timeout_seconds,
            provider=preset["provider"],
            model=preset["model"],
            base_url=preset["base_url"],
            api_key_env=preset["api_key_env"],
            temperature=preset["temperature"],
            max_tokens=preset["max_tokens"],
            system_prompt=preset.get("system_prompt") or target.system_prompt,
        )
    if not (target.model or "").strip():
        raise LlmConfigError("大模型目标必须填写模型名（model）")
    provider = target.provider or "openai-compatible"
    base_url = target.base_url or LLM_DEFAULT_BASE_URLS[provider]
    _ensure_safe_llm_base_url(base_url)
    key, env_name = resolve_api_key(target, env=env)
    if not key:
        raise LlmConfigError(f"缺少 API Key：请设置环境变量 {env_name}（或写入 .env）")
    return target.model_copy(
        update={
            "provider": provider,
            "base_url": base_url,
            "api_key_env": target.api_key_env or env_name,
        }
    )
