from functools import cached_property
from pathlib import Path
from typing import Annotated

from anyio import from_thread
from pydantic import BaseModel, Field, StringConstraints
from pydantic_ai import Agent
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import UsageLimits

from wealth_api.config import LUNA_MODEL

Phrase = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]+$"
    ),
]
PROMPT = Path(__file__).with_name("query_expansion.md")


class QueryExpansion(BaseModel):
    related_queries: list[Phrase] = Field(max_length=3)


class PydanticQueryExpander:
    def __init__(self, model: str) -> None:
        self.model = model

    @cached_property
    def agent(self) -> Agent[None, QueryExpansion]:
        settings = ModelSettings()
        if self.model.startswith("openai:"):
            from pydantic_ai.models.openai import OpenAIResponsesModelSettings

            options = OpenAIResponsesModelSettings(openai_store=False)
            if self.model == LUNA_MODEL:
                options["openai_reasoning_effort"] = "none"
            settings = options
        settings["max_tokens"] = 256
        settings["request_timeout"] = 6
        settings["max_retries"] = 0
        return Agent(
            self.model,
            output_type=QueryExpansion,
            instructions=PROMPT.read_text(encoding="utf-8").strip(),
            model_settings=settings,
            retries=0,
        )

    def expand(self, query: str) -> list[str]:
        # FastAPI runs sync endpoints in worker threads. Share the app's event loop
        # for the provider's async HTTP client across requests.
        agent = self.agent

        async def run() -> list[str]:
            result = await agent.run(query, usage_limits=UsageLimits(request_limit=1))
            return result.output.related_queries

        return from_thread.run(run)
