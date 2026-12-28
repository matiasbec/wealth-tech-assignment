import anyio
import pytest
from pydantic import ValidationError
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.test import TestModel

from wealth_api.config import PROVIDER_KEYS, configured_model
from wealth_api.infrastructure.query_expansion import (
    PydanticQueryExpander,
    QueryExpansion,
)


def test_model_requires_a_matching_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert configured_model() is None
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    assert configured_model() == "openai:gpt-6-luna"
    monkeypatch.setenv("LLM_MODEL", "")
    assert configured_model() == "openai:gpt-6-luna"
    monkeypatch.setenv("LLM_MODEL", "anthropic:claude-haiku-4-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert configured_model() is None


@pytest.mark.parametrize(
    "model",
    [
        "openai:gpt-6-luna",
        "anthropic:claude-haiku-4-5",
        "google:gemini-3-flash-preview",
    ],
)
def test_structured_expansion_without_external_requests(
    monkeypatch: pytest.MonkeyPatch, model: str
) -> None:
    monkeypatch.setenv("LLM_MODEL", model)
    monkeypatch.setenv(PROVIDER_KEYS[model.split(":")[0]], "dummy")
    assert configured_model() == model
    with override_allow_model_requests(False):
        expander = PydanticQueryExpander(model)
        fake = TestModel(custom_output_args={"related_queries": [" utility bill "]})
        with expander.agent.override(model=fake):
            assert anyio.run(
                anyio.to_thread.run_sync, expander.expand, "address proof"
            ) == ["utility bill"]


@pytest.mark.parametrize("queries", [["a"] * 4, ["  "], ["a" * 121], ["a\x00b"]])
def test_reject_invalid_expansions(queries: list[str]) -> None:
    with pytest.raises(ValidationError):
        QueryExpansion(related_queries=queries)
