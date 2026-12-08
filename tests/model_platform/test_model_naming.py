"""Model naming/sorting rules shared with the web UI (015 T036)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from model_platform.model_naming import configured_model_id, display_name, sort_models

CASES = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "model_naming_cases.json").read_text()
)


@pytest.mark.parametrize("case", CASES["cases"])
def test_display_name_cases(case) -> None:
    assert display_name(case["provider"], case["model_id"], case) == case["expected"]


@pytest.mark.parametrize("case", CASES["sort_cases"])
def test_sort_cases(case) -> None:
    ordered = sort_models(case["items"], case)
    assert [f"{item['provider']}/{item['model_id']}" for item in ordered] == case["expected"]


def test_configured_model_id_strips_provider_only_when_bare() -> None:
    assert configured_model_id("openai/gpt-4o", {"bare_model_ids": True}) == "gpt-4o"
    assert configured_model_id("openai/gpt-4o", {"bare_model_ids": False}) == "openai/gpt-4o"
    assert configured_model_id("gpt-4o", {"bare_model_ids": True}) == "gpt-4o"
