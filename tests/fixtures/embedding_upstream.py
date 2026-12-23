"""Deterministic test helper for OpenAI-compatible embedding upstreams (021)."""

from __future__ import annotations

import base64
import struct
from typing import Any


class FakeEmbeddingUpstream:
    """In-process fake upstream implementing the gateway upstream.embed contract."""

    def __init__(self, *, response: Any = None, calls: list[dict[str, Any]] | None = None):
        self.response = response
        self.calls = calls if calls is not None else []
        self.fail = False

    async def complete(self, resolved, payload):
        raise AssertionError("not used")

    async def stream(self, resolved, payload):
        raise AssertionError("not used")

    async def embed(self, resolved, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(payload)
        if self.fail:
            raise RuntimeError("upstream should not be called")
        if callable(self.response):
            return self.response(resolved, payload)
        if self.response is not None:
            return self.response
        texts = payload["input"] if isinstance(payload["input"], list) else [payload["input"]]
        encoding = payload.get("encoding_format", "float")
        data = []
        for index, text in enumerate(texts):
            vector = [float((len(str(text)) + index) % 5) + 0.1, 0.2]
            if encoding == "base64":
                encoded = base64.b64encode(
                    b"".join(struct.pack("<f", item) for item in vector)
                ).decode("ascii")
                embedding: Any = encoded
            else:
                embedding = vector
            data.append({"object": "embedding", "index": index, "embedding": embedding})
        return {
            "object": "list",
            "data": data,
            "model": resolved.model_id,
            "usage": {"prompt_tokens": 7, "total_tokens": 7},
        }
