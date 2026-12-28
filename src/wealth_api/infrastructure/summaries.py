from collections.abc import AsyncGenerator
from functools import cached_property
from pathlib import Path

from pydantic_ai import Agent
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import UsageLimits

from wealth_api.infrastructure.llm import model_settings

PROMPT = Path(__file__).with_name("summary.md")
TIMEOUT_SECONDS = 30
DETAILED = (
    "Group related facts in short paragraphs. "
    "Cover material figures, conditions, exceptions and pending actions across "
    "the document. Keep short documents brief and avoid repetition."
)


class PydanticDocumentSummarizer:
    def __init__(self, model: str) -> None:
        self.model = model

    @cached_property
    def agent(self) -> Agent[None, str]:
        return Agent(
            self.model,
            instructions=PROMPT.read_text(encoding="utf-8").strip(),
            model_settings=model_settings(
                self.model, max_tokens=512, timeout=TIMEOUT_SECONDS
            ),
            retries=0,
        )

    async def stream(
        self, content: str, *, max_words: int, detailed: bool
    ) -> AsyncGenerator[str, None]:
        instructions = (
            f"Use at most {max_words} words." if max_words > 1 else "Use one word."
        )
        if detailed:
            instructions += " " + DETAILED
        async with self.agent.run_stream(
            content,
            instructions=instructions,
            model_settings=ModelSettings(max_tokens=1024) if detailed else None,
            usage_limits=UsageLimits(request_limit=1),
            timeout=TIMEOUT_SECONDS,
        ) as result:
            async for delta in result.stream_text(delta=True, debounce_by=None):
                if delta:
                    yield delta
            if result.response.finish_reason not in (None, "stop"):
                raise RuntimeError("Incomplete summary")
