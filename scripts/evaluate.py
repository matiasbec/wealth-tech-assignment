"""Evaluate retrieval on the synthetic corpus with an isolated PostgreSQL transaction."""

import csv
import json
import math
import os
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from itertools import product
from pathlib import Path
from statistics import fmean
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, TypeAdapter
from sqlalchemy import URL, Connection, create_engine, make_url
from sqlalchemy.orm import sessionmaker

from scripts.seed import DATA, load_profiles
from wealth_api.application.documents import CHUNK_TOKENS, OVERLAP_TOKENS
from wealth_api.application.ports import IndexedChunk, Pooling
from wealth_api.application.search import (
    RANKING_CANDIDATES,
    RESULT_LIMIT,
    RRF_K,
    fuse_rankings,
)
from wealth_api.domain.models import Client, Document
from wealth_api.infrastructure.db.repositories import (
    SQLAlchemyClientRepository,
    SQLAlchemyDocumentRepository,
)
from wealth_api.infrastructure.db.search import PostgresDocumentSearchEngine
from wealth_api.infrastructure.db.tables import Base
from wealth_api.infrastructure.embeddings import BGE_QUERY_PREFIX, BgeEncoder

PREFIXES = {
    "raw": "",
    "context": "A document for ",
    "bge": BGE_QUERY_PREFIX,
}
POOLING_OPTIONS: tuple[Pooling, ...] = (0, 1, 2, 4, "max")
THRESHOLDS = (0.45, 0.50, 0.55, 0.60, 0.65)
RRF_CONSTANTS = (0, 1, 2, 3, 5, 10, 60)
OUTPUT = Path("evaluation")


class Case(BaseModel):
    query: str
    relevance: dict[str, int]
    expect_empty: bool = False
    expected_any: tuple[str, ...] = ()


@dataclass(frozen=True)
class Config:
    method: str
    encoding: str = ""
    p: Pooling | None = None
    threshold: float = 0.0
    rrf_k: int | None = None


# Freeze the original settings so future tuning never changes the reference.
BASELINE = Config("hybrid", "raw", 2, 0.50, 1)


def grid() -> list[Config]:
    configs = [Config("lexical")]
    for encoding, p, threshold in product(PREFIXES, POOLING_OPTIONS, THRESHOLDS):
        configs.append(Config("semantic", encoding, p, threshold))
        configs.extend(
            Config("hybrid", encoding, p, threshold, k) for k in RRF_CONSTANTS
        )
    return configs


def dcg(grades: list[int]) -> float:
    return sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(grades[:5]))


type Metrics = dict[str, float | None]


def measure(case: Case, titles: list[str]) -> Metrics:
    grades = [case.relevance.get(t, 0) for t in titles[:RESULT_LIMIT]]
    ideal = sorted(case.relevance.values(), reverse=True)
    relevant = sum(g > 0 for g in ideal)
    first = next((i for i, g in enumerate(grades, 1) if g > 0), None)
    return {
        "ndcg_at_5": dcg(grades) / dcg(ideal) if relevant else None,
        "recall_at_5": sum(g > 0 for g in grades[:5]) / relevant if relevant else None,
        "mrr_at_10": (1 / first if first else 0.0) if relevant else None,
        "false_positive_rate": float(bool(titles)) if case.expect_empty else None,
        "expected_hit_at_10": float(
            bool(set(case.expected_any).intersection(titles[:RESULT_LIMIT]))
        )
        if case.expected_any
        else None,
    }


def average(rows: list[Metrics]) -> Metrics:
    result: Metrics = {}
    for name in rows[0]:
        values = [v for row in rows if (v := row[name]) is not None]
        result[name] = fmean(values) if values else None
    return result


def select_config(scores: dict[Config, Metrics]) -> Config:
    # Keep the existing RRF constant on a metric tie, then use grid order.
    def key(c: Config) -> tuple[float, ...]:
        m = scores[c]
        return (
            m["ndcg_at_5"] or 0,
            -(m["false_positive_rate"] or 0),
            m["recall_at_5"] or 0,
            m["mrr_at_10"] or 0,
            c.rrf_k == RRF_K,
        )

    return max((c for c in scores if c.method == "hybrid"), key=key)


type Corpus = list[tuple[Client, Document, list[IndexedChunk]]]


def encode_corpus(encoder: BgeEncoder) -> Corpus:
    corpus: Corpus = []
    for profile in load_profiles():
        client = Client(
            id=uuid5(NAMESPACE_URL, profile.email + profile.first_name),
            **profile.model_dump(exclude={"documents"}),
        )
        for data in profile.documents:
            # Keep tie breaks stable across fresh databases, independent of insertion order.
            doc = Document(
                uuid5(NAMESPACE_URL, data.title),
                client.id,
                data.title,
                data.content,
                datetime.now(UTC),
            )
            corpus.append((client, doc, encoder.encode(data.content)))
    return corpus


def index_corpus(db: Connection, corpus: Corpus) -> PostgresDocumentSearchEngine:
    db.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
    db.exec_driver_sql("CREATE SCHEMA evaluation")
    db.exec_driver_sql("SET LOCAL search_path TO evaluation, public")
    Base.metadata.create_all(db, checkfirst=False)
    sessions = sessionmaker(db, join_transaction_mode="create_savepoint")
    clients = SQLAlchemyClientRepository(sessions)
    documents = SQLAlchemyDocumentRepository(sessions)
    seen: set[UUID] = set()
    for client, doc, chunks in corpus:
        if client.id not in seen:
            clients.add(client)
            seen.add(client.id)
        documents.add(doc, chunks)
    return PostgresDocumentSearchEngine(sessions)


type Row = dict[str, object]


def run_split(
    split: str,
    cases: list[Case],
    configs: list[Config],
    encoder: BgeEncoder,
    corpus: Corpus,
    db: Connection,
    details: list[Row],
) -> dict[Config, Metrics]:
    settings: dict[str, set[tuple[Pooling, float]]] = defaultdict(set)
    for c in configs:
        if c.p is not None:
            settings[c.encoding].add((c.p, c.threshold))
    embeddings = {
        (case.query, name): encoder.encode_query(case.query, prefix=PREFIXES[name])
        for case in cases
        for name in settings
    }
    metrics: dict[Config, list[Metrics]] = defaultdict(list)
    # A fresh schema per split is rolled back with all fixtures, including on error.
    transaction = db.begin()
    try:
        engine = index_corpus(db, corpus)
        for case in cases:
            lexical = engine.search_lexical(case.query, limit=RANKING_CANDIDATES)
            rankings = {
                (name, p, threshold): engine.search_semantic(
                    embeddings[case.query, name],
                    candidate_chunks=None,
                    pooling=p,
                    threshold=threshold,
                    limit=RANKING_CANDIDATES,
                )
                for name, params in settings.items()
                for p, threshold in params
            }
            for config in configs:
                matches = lexical
                if config.p is not None:
                    matches = rankings[config.encoding, config.p, config.threshold]
                    if config.rrf_k is not None:
                        matches = fuse_rankings(lexical, matches, k=config.rrf_k)
                titles = [d.title for d in matches[:RESULT_LIMIT]]
                row = measure(case, titles)
                metrics[config].append(row)
                details.append(
                    {
                        "split": split,
                        **asdict(config),
                        "query": case.query,
                        **row,
                        "titles": json.dumps(titles, ensure_ascii=False),
                    }
                )
    finally:
        transaction.rollback()
    return {config: average(rows) for config, rows in metrics.items()}


def write_csv(filename: str, rows: list[Row]) -> None:
    with (OUTPUT / filename).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def prepare_evaluation() -> tuple[URL, dict[str, list[Case]], BgeEncoder, Corpus]:
    url = make_url(os.environ["TEST_DATABASE_URL"])
    if url.host != "test-db" or url.database != "wealth_test":
        raise ValueError("Evaluation requires the isolated Compose test database")
    cases = TypeAdapter(dict[str, list[Case]]).validate_json(
        DATA.with_name("relevance.json").read_bytes()
    )
    encoder = BgeEncoder(
        Path("model"), chunk_tokens=CHUNK_TOKENS, overlap=OVERLAP_TOKENS
    )
    corpus = encode_corpus(encoder)
    titles = {doc.title for _, doc, _ in corpus}
    if len(titles) != len(corpus) or any(
        (set(case.relevance) | set(case.expected_any)) - titles
        for group in cases.values()
        for case in group
    ):
        raise ValueError("Document titles must be unique and cover every label")

    return url, cases, encoder, corpus


def main() -> None:
    url, cases, encoder, corpus = prepare_evaluation()
    details: list[Row] = []
    with create_engine(url).connect() as db:
        calibration = run_split(
            "calibration", cases["calibration"], grid(), encoder, corpus, db, details
        )
        selected = select_config(calibration)
        validation = run_split(
            "validation",
            cases["validation"],
            list(dict.fromkeys([BASELINE, selected])),
            encoder,
            corpus,
            db,
            details,
        )
    rows: list[Row] = [
        {"split": split, **asdict(config), **metrics}
        for split, scores in [("calibration", calibration), ("validation", validation)]
        for config, metrics in scores.items()
    ]
    summary = {
        "documents": len(corpus),
        "chunks": sum(len(chunks) for _, _, chunks in corpus),
        "queries": {name: len(group) for name, group in cases.items()},
        "calibration_configurations": len(calibration),
        **{
            label: {
                "config": asdict(config),
                "calibration": calibration[config],
                "validation": validation[config],
            }
            for label, config in [("baseline", BASELINE), ("selected", selected)]
        },
    }
    OUTPUT.mkdir(exist_ok=True)
    write_csv("results.csv", rows)
    write_csv("query_results.csv", details)
    report = json.dumps(summary, indent=2, allow_nan=False)
    (OUTPUT / "summary.json").write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
