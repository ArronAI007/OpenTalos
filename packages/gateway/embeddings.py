"""Validation, token estimation and response normalization for embeddings (021)."""

from __future__ import annotations

import base64
import binascii
import math
from typing import Any

from gateway.errors import GatewayError

MAX_EMBEDDING_RESPONSE_BYTES = 16 * 1024 * 1024
DEFAULT_EMBEDDING_CONFIG = {
    "max_inputs": 128,
    "max_chars_per_input": 32000,
    "max_total_chars": 256000,
}
_EMBEDDING_CONFIG_BOUNDS = {
    "max_inputs": (1, 1024),
    "max_chars_per_input": (1, 1_000_000),
    "max_total_chars": (1, 4_000_000),
}


class EmbeddingResponseError(ValueError):
    """Raised when an upstream embedding payload violates the contract."""


def _invalid(detail: str, status_code: int = 400) -> GatewayError:
    return GatewayError("invalid_request", detail, status_code=status_code)


def config_snapshot(config: dict[str, Any] | None) -> dict[str, int]:
    result = dict(DEFAULT_EMBEDDING_CONFIG)
    if isinstance(config, dict):
        for key in result:
            value = config.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                result[key] = value
    return result


def input_texts(value: str | list[str]) -> list[str]:
    return [value] if isinstance(value, str) else list(value)


def estimate_embedding_tokens(texts: list[str]) -> int:
    total_bytes = sum(len(str(text).encode("utf-8")) for text in texts)
    return max(1, math.ceil(total_bytes / 3))


def validate_embedding_payload(
    payload: dict[str, Any], config: dict[str, Any] | None = None
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise _invalid("request body must be a JSON object")
    limits = config_snapshot(config)
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip():
        raise _invalid("model is required")
    model = model.strip()
    if len(model) > 200:
        raise _invalid("model must be 200 characters or fewer")
    raw_input = payload.get("input")
    if isinstance(raw_input, str):
        if not raw_input.strip():
            raise _invalid("input must not be empty")
        inputs = [raw_input]
        keep_string = True
    elif isinstance(raw_input, list):
        if not raw_input:
            raise _invalid("input array must not be empty")
        if any(not isinstance(item, str) or not item.strip() for item in raw_input):
            raise _invalid("input array must contain non-empty strings")
        inputs = list(raw_input)
        keep_string = False
    else:
        raise _invalid("input must be a string or an array of strings")
    if len(inputs) > limits["max_inputs"]:
        raise _invalid(
            f"input array exceeds max_inputs ({limits['max_inputs']})", status_code=413
        )
    for text in inputs:
        if len(text) > limits["max_chars_per_input"]:
            raise _invalid(
                f"input exceeds max_chars_per_input ({limits['max_chars_per_input']})",
                status_code=413,
            )
    if sum(len(text) for text in inputs) > limits["max_total_chars"]:
        raise _invalid(
            f"input total exceeds max_total_chars ({limits['max_total_chars']})",
            status_code=413,
        )
    encoding = payload.get("encoding_format", "float")
    if encoding not in {"float", "base64"}:
        raise _invalid("encoding_format must be float or base64")
    dimensions = payload.get("dimensions")
    if dimensions is not None and (
        isinstance(dimensions, bool)
        or not isinstance(dimensions, int)
        or dimensions <= 0
    ):
        raise _invalid("dimensions must be a positive integer")
    if payload.get("stream") is True:
        raise _invalid("streaming is not supported for embeddings")
    normalized: dict[str, Any] = {
        "model": model,
        "input": raw_input if keep_string else inputs,
        "encoding_format": encoding,
    }
    if dimensions is not None:
        normalized["dimensions"] = dimensions
    return normalized


def _valid_positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _valid_vector(value: Any, encoding_format: str) -> Any:
    if encoding_format == "float":
        if not isinstance(value, list) or not value:
            raise EmbeddingResponseError("embedding must be a non-empty numeric array")
        for item in value:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise EmbeddingResponseError("embedding contains a non-numeric value")
            if not math.isfinite(float(item)):
                raise EmbeddingResponseError("embedding contains a non-finite value")
        return value
    if not isinstance(value, str) or not value:
        raise EmbeddingResponseError("embedding must be a non-empty base64 string")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as error:
        raise EmbeddingResponseError("embedding is not valid base64") from error
    if not decoded or len(decoded) % 4 != 0:
        raise EmbeddingResponseError("base64 embedding byte length is invalid")
    return value


def normalize_embedding_response(
    response: Any,
    *,
    requested_model: str,
    input_count: int,
    encoding_format: str,
    input_texts: list[str],
) -> tuple[dict[str, Any], dict[str, int], bool]:
    if not isinstance(response, dict):
        raise EmbeddingResponseError("upstream embedding response must be an object")
    data = response.get("data")
    if not isinstance(data, list) or len(data) != input_count:
        raise EmbeddingResponseError("upstream embedding data length mismatch")
    by_index: dict[int, Any] = {}
    dimension: int | None = None
    for item in data:
        if not isinstance(item, dict):
            raise EmbeddingResponseError("embedding item must be an object")
        index = item.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < input_count:
            raise EmbeddingResponseError("embedding index is missing or out of range")
        if index in by_index:
            raise EmbeddingResponseError("embedding index is duplicated")
        vector = _valid_vector(item.get("embedding"), encoding_format)
        if encoding_format == "float":
            current_dimension = len(vector)
        else:
            current_dimension = len(base64.b64decode(vector, validate=True))
        if dimension is None:
            dimension = current_dimension
        elif current_dimension != dimension:
            raise EmbeddingResponseError("embedding dimensions are inconsistent")
        by_index[index] = vector
    if len(by_index) != input_count:
        raise EmbeddingResponseError("embedding indexes do not cover all inputs")
    usage_raw = response.get("usage")
    prompt_tokens = None
    if isinstance(usage_raw, dict):
        prompt_tokens = _valid_positive_int(usage_raw.get("prompt_tokens"))
    estimated = prompt_tokens is None
    if prompt_tokens is None:
        prompt_tokens = estimate_embedding_tokens(input_texts)
    normalized = {
        "object": "list",
        "data": [
            {"object": "embedding", "index": index, "embedding": by_index[index]}
            for index in range(input_count)
        ],
        "model": requested_model,
        "usage": {"prompt_tokens": prompt_tokens, "total_tokens": prompt_tokens},
    }
    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": 0,
        "total_tokens": prompt_tokens,
    }
    return normalized, usage, estimated


def validate_embedding_config_update(data: dict[str, Any], current: dict[str, Any]) -> dict[str, int]:
    """Validate a platform embedding-config partial update (used by control plane API)."""
    if not isinstance(data, dict) or not data:
        raise ValueError("embedding config update must not be empty")
    unknown = set(data) - set(_EMBEDDING_CONFIG_BOUNDS)
    if unknown:
        raise ValueError(f"unknown embedding config keys: {', '.join(sorted(unknown))}")
    merged = {key: int(current.get(key, DEFAULT_EMBEDDING_CONFIG[key])) for key in DEFAULT_EMBEDDING_CONFIG}
    for key, value in data.items():
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{key} must be an integer")
        low, high = _EMBEDDING_CONFIG_BOUNDS[key]
        if not low <= value <= high:
            raise ValueError(f"{key} must be between {low} and {high}")
        merged[key] = value
    if merged["max_total_chars"] < merged["max_chars_per_input"]:
        raise ValueError("max_total_chars must be greater than or equal to max_chars_per_input")
    return merged
