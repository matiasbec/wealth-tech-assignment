"""Validate and summarize the optional live Luna capture for offline replay."""

from collections import Counter
from math import ceil
from pathlib import Path
from statistics import median, stdev

from pydantic import BaseModel, Field

from scripts.evaluate import Metrics, Row
from wealth_api.application.search import distinct_phrases


class Sample(BaseModel, extra="forbid"):
    run: int = Field(ge=1, le=10)
    query: str
    latency_ms: int = Field(ge=0)
    phrases: list[str] | None = Field(default=None, max_length=3)
    error: str | None = None
    input_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)


def load_samples(
    path: Path, queries: set[str]
) -> tuple[list[dict[str, list[str]]], Row]:
    rounds: list[dict[str, list[str]]] = [{} for _ in range(10)]
    samples = [
        Sample.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    for sample in samples:
        batch = rounds[sample.run - 1]
        if sample.query in batch or sample.query not in queries:
            raise ValueError("Duplicate or unknown query in capture")
        if (sample.error is None) == (sample.phrases is None):
            raise ValueError("Expected either an error or a list of phrases")
        batch[sample.query] = distinct_phrases(sample.query, sample.phrases or [])
    if any(set(batch) != queries for batch in rounds):
        raise ValueError("Incomplete capture: each round must cover all queries")

    latencies = sorted(s.latency_ms for s in samples)
    usage: Row = {
        "requests": len(samples),
        "errors": dict(Counter(s.error for s in samples if s.error)),
        "empty_responses": sum(s.phrases == [] for s in samples),
        "local_fallbacks": sum(not p for batch in rounds for p in batch.values()),
        "p50_ms": median(latencies),
        "p95_ms": latencies[ceil(0.95 * len(samples)) - 1],
        "input_tokens": sum(s.input_tokens for s in samples),
        "cached_tokens": sum(s.cached_tokens for s in samples),
        "output_tokens": sum(s.output_tokens for s in samples),
    }
    return rounds, usage


def deviations(rounds: list[Metrics]) -> Metrics:
    """Sample standard deviation between round means, not between queries."""
    result: Metrics = {}
    for name in rounds[0]:
        values = [v for row in rounds if (v := row[name]) is not None]
        result[name + "_sd"] = stdev(values) if len(values) > 1 else None
    return result
