import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelMessage, UserPromptPart
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import AgentInfo, FunctionModel
from scripts.evaluate_summaries import (
    BASELINE,
    DATA,
    LIVE,
    Sample,
    documents,
    measure,
    replay,
)

from wealth_api.config import LUNA_MODEL
from wealth_api.infrastructure.summaries import PydanticDocumentSummarizer


def test_measure_records_complete_output_and_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "dummy")
    content = documents()["opening"]

    async def provider(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        assert [
            p.content
            for m in messages
            for p in m.parts
            if isinstance(p, UserPromptPart)
        ] == [content]
        assert info.model_settings and info.model_settings["max_tokens"] == 1024
        yield "One"
        yield " response."

    summarizer = PydanticDocumentSummarizer(LUNA_MODEL)
    with (
        override_allow_model_requests(False),
        summarizer.agent.override(model=FunctionModel(stream_function=provider)),
    ):
        row = asyncio.run(measure(summarizer, "opening", content, True))
    assert row.summary == "One response."
    assert row.input_tokens > 0 and row.output_tokens > 0
    assert 0 <= row.first_ms <= row.total_ms


@pytest.mark.parametrize("baseline, total", [(True, 16), (False, 20)])
def test_replay_requires_paired_samples_and_unchanged_sources(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], baseline: bool, total: int
) -> None:
    cases = documents(baseline=baseline)
    path = BASELINE if baseline else DATA / LIVE.name
    with override_allow_model_requests(False):
        replay(path, cases)
    report = capsys.readouterr().out.splitlines()
    assert [line.split()[:2] for line in report[-3:]] == [
        ["brief", "5"],
        ["detailed", "5"],
        ["all", str(total)],
    ]
    samples = [
        Sample.model_validate_json(line) for line in path.read_bytes().splitlines()
    ]
    assert all(r.summary.strip() for r in samples)
    broken = tmp_path / "duplicate.jsonl"
    broken.write_text(
        "\n".join(r.model_dump_json() for r in [*samples[1:], samples[1]]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="one result"):
        replay(broken, cases)
    with pytest.raises(ValueError, match="Source changed"):
        replay(path, cases | {"water": "different text"})
