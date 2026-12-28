"""Explicitly opt in to a paid capture on synthetic queries only."""

import argparse
import asyncio
import json
from pathlib import Path
from random import Random
from time import perf_counter

from pydantic_ai.usage import UsageLimits

from scripts.seed import DATA
from wealth_api.config import LUNA_MODEL, configured_model
from wealth_api.infrastructure.query_expansion import PydanticQueryExpander

OUTPUT = Path("evaluation/luna_samples.jsonl")


async def capture() -> None:
    if configured_model() != LUNA_MODEL:
        raise ValueError("Configure the default Luna model and OPENAI_API_KEY")
    # Read only the keys, never send labels, previous phrases or documents.
    queries = list(json.loads(DATA.with_name("luna_expansions.json").read_bytes()))
    if len(queries) != 30:
        raise ValueError("Expected 30 synthetic queries")
    agent = PydanticQueryExpander(LUNA_MODEL).agent
    rng = Random(52)
    slots = asyncio.Semaphore(3)
    OUTPUT.parent.mkdir(exist_ok=True)
    with OUTPUT.open("x", encoding="utf-8") as out:

        async def sample(run: int, query: str) -> bool:
            async with slots:
                row: dict[str, object] = {"run": run, "query": query}
                start = perf_counter()
                try:
                    result = await agent.run(
                        query, usage_limits=UsageLimits(request_limit=1)
                    )
                except Exception as exc:
                    row["error"] = type(exc).__name__
                else:
                    row.update(
                        phrases=result.output.related_queries,
                        input_tokens=result.usage.input_tokens,
                        cached_tokens=result.usage.cache_read_tokens,
                        output_tokens=result.usage.output_tokens,
                    )
                row["latency_ms"] = round(1000 * (perf_counter() - start))
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                return "error" not in row

        for run in range(1, 11):
            rng.shuffle(queries)
            ok = await asyncio.gather(*(sample(run, q) for q in queries))
            print(f"Round {run}: {sum(ok)}/{len(ok)} successful", flush=True)
            if not any(ok):
                raise RuntimeError("All requests failed. Stopping capture.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", required=True, help="Make 300 paid Luna requests"
    )
    parser.parse_args()
    asyncio.run(capture())
