"""Pure embedding validation, estimation and response normalization tests (021 T007)."""

from __future__ import annotations

import base64
import struct

import pytest
from gateway.embeddings import (
    EmbeddingResponseError,
    estimate_embedding_tokens,
    normalize_embedding_response,
    validate_embedding_payload,
)
from gateway.errors import GatewayError


def test_validate_embedding_payload_limits_and_errors() -> None:
    config = {"max_inputs": 2, "max_chars_per_input": 5, "max_total_chars": 7}
    assert validate_embedding_payload(
        {"model": "m", "input": ["abc", "def"], "encoding_format": "base64", "dimensions": 2},
        config,
    ) == {"model": "m", "input": ["abc", "def"], "encoding_format": "base64", "dimensions": 2}
    for payload, status in (
        ({}, 400),
        ({"model": "m"}, 400),
        ({"model": "m", "input": []}, 400),
        ({"model": "m", "input": ["ok", "  "]}, 400),
        ({"model": "m", "input": "hi", "encoding_format": "xml"}, 400),
        ({"model": "m", "input": "hi", "dimensions": 0}, 400),
        ({"model": "m", "input": "hi", "dimensions": True}, 400),
        ({"model": "m", "input": "hi", "stream": True}, 400),
        ({"model": "m", "input": ["a", "b", "c"]}, 413),
        ({"model": "m", "input": "abcdef"}, 413),
        ({"model": "m", "input": ["abcd", "efgh"]}, 413),
    ):
        with pytest.raises(GatewayError) as error:
            validate_embedding_payload(payload, config)
        assert error.value.failure_class == "invalid_request"
        assert error.value.status_code == status


def test_token_estimate_and_response_normalization() -> None:
    assert estimate_embedding_tokens(["a中b"]) == 2  # 5 UTF-8 bytes -> ceil(5/3)
    assert estimate_embedding_tokens(["a"]) == 1
    vector = [0.1, 0.2]
    encoded = base64.b64encode(b"".join(struct.pack("<f", item) for item in vector)).decode()
    response = {
        "object": "list",
        "data": [
            {"object": "embedding", "index": 1, "embedding": vector},
            {"object": "embedding", "index": 0, "embedding": vector},
        ],
        "model": "upstream",
        "usage": {"prompt_tokens": 9, "total_tokens": 999},
    }
    normalized, usage, estimated = normalize_embedding_response(
        response, requested_model="req-model", input_count=2, encoding_format="float",
        input_texts=["a", "b"],
    )
    assert [d["index"] for d in normalized["data"]] == [0, 1]
    assert normalized["model"] == "req-model"
    assert normalized["usage"] == {"prompt_tokens": 9, "total_tokens": 9}
    assert usage == {"prompt_tokens": 9, "completion_tokens": 0, "total_tokens": 9}
    assert estimated is False
    no_usage = {"data": [{"index": 0, "embedding": encoded}]}
    normalized_b64, usage_b64, estimated_b64 = normalize_embedding_response(
        no_usage, requested_model="m", input_count=1, encoding_format="base64",
        input_texts=["a", "b"],
    )
    assert normalized_b64["data"][0]["embedding"] == encoded
    assert usage_b64["prompt_tokens"] == 1 and estimated_b64 is True
    for bad in (
        {"data": []},
        {"data": [{"index": 2, "embedding": [1.0]}]},
        {"data": [{"index": 0, "embedding": [1.0]}, {"index": 0, "embedding": [1.0]}]},
        {"data": [{"index": 0, "embedding": [1.0]}, {"index": 1, "embedding": [1.0, 2.0]}]},
        {"data": [{"index": 0, "embedding": ["x"]}]},
        {"data": [{"index": 0, "embedding": "not-base64"}]},
    ):
        data = bad.get("data") or []
        count = len(data) or 1
        encoding = "base64" if data and isinstance(data[0].get("embedding", ""), str) else "float"
        with pytest.raises(EmbeddingResponseError):
            normalize_embedding_response(
                bad, requested_model="m", input_count=count, encoding_format=encoding,
                input_texts=["a"],
            )
