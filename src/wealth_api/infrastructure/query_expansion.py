from functools import cached_property
from pathlib import Path
from typing import Annotated

from anyio import from_thread
from pydantic import BaseModel, Field, StringConstraints
from pydantic_ai import Agent
from pydantic_ai.usage import UsageLimits

from wealth_api.infrastructure.llm import model_settings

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
        return Agent(
            self.model,
            output_type=QueryExpansion,
            instructions=PROMPT.read_text(encoding="utf-8").strip(),
            model_settings=model_settings(self.model, max_tokens=256, timeout=6),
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
