"""image_model drives the media backend (015 T038/T043)."""

from media_platform.backends import configured_image_model, OpenAIImageBackend


def test_configured_image_model_defaults_and_override() -> None:
    assert configured_image_model({}) == "gpt-image-1"
    assert configured_image_model({"image_model": "  "}) == "gpt-image-1"
    assert configured_image_model({"image_model": "openai/gpt-image-1"}) == "openai/gpt-image-1"


def test_backend_sends_the_configured_model() -> None:
    backend = OpenAIImageBackend("sk-x", model=configured_image_model({"image_model": "gpt-image-2"}))
    assert backend.model == "gpt-image-2"
