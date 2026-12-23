"""Fixed guardrail enums and platform configuration defaults (020)."""

from __future__ import annotations

CATEGORIES = (
    "hate", "harassment", "sexual", "violence", "self_harm", "illegal",
    "credentials", "sensitive_data", "prompt_injection", "custom",
)
CONTENT_CATEGORIES = ("hate", "harassment", "sexual", "violence", "self_harm", "illegal")
ACTIONS = ("block", "redact", "warn")
STAGES = ("request", "response", "both")
MATCH_TYPES = ("builtin", "regex", "keyword", "provider")
PROVIDER_CATEGORIES = tuple(c for c in CATEGORIES if c != "custom")
PROVIDER_TYPES = ("http", "plugin")
FAIL_MODES = ("fail_closed", "fail_open")
RESULT_VALUES = ("allowed", "matched", "provider_error", "fail_open", "fail_closed")
EVENT_ACTIONS = ("allow", "block", "redact", "warn")
EVENT_STAGES = ("request", "response", "provider")
EVENT_SOURCES = ("local", "external", "system")
HEALTH_STATUSES = ("unknown", "ok", "error")
REDACTION_PREFIX = "[REDACTED:"
PRIVACY_PREVIEW_PREFIX = "[PRIVACY:"

DEFAULT_CONFIG: dict[str, object] = {
    "external_provider_allowed": True,
    "max_policies_per_tenant": 20,
    "max_rules_per_policy": 100,
    "max_scan_chars": 200000,
    "stream_buffer_default_chars": 512,
    "stream_buffer_max_chars": 4096,
    "external_timeout_max_seconds": 10,
    "external_response_max_bytes": 65536,
    "event_retention_days": 90,
    "auto_apply_platform_template": False,
}

CONFIG_BOUNDS: dict[str, tuple[int, int]] = {
    "max_policies_per_tenant": (1, 200),
    "max_rules_per_policy": (1, 500),
    "max_scan_chars": (1000, 2_000_000),
    "stream_buffer_default_chars": (64, 4096),
    "stream_buffer_max_chars": (64, 4096),
    "external_timeout_max_seconds": (1, 60),
    "external_response_max_bytes": (1024, 1_048_576),
    "event_retention_days": (1, 3650),
}
