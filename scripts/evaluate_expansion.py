"""Compare RRF settings offline with fixed GPT-6 Luna phrases and passage rankings."""

import argparse
import json
from dataclasses import asdict, dataclass
from itertools import product
from pathlib import Path

from pydantic import TypeAdapter
from sqlalchemy import create_engine

from scripts.evaluate import (
    OUTPUT,
    RRF_CONSTANTS,
    Case,
    Metrics,
    Row,
    average,
    index_corpus,
    measure,
    prepare_evaluation,
    write_csv,
)
from scripts.luna_samples import deviations, load_samples
from scripts.seed import DATA
from wealth_api.application.search import RankingPair, fuse_rankings, retrieve


@dataclass(frozen=True)
class Fusion:
    k: int = 1
    expansion_weight: float = 1.0
    semantic_weight: float = 1.0
    limit: int = 3


LOCAL = Fusion(limit=0)
BASELINE = Fusion()  # Freeze the 5.1 policy, independent of future API defaults.
WEIGHTS = (0.25, 0.5, 1.0, 2.0, 4.0)


def grid() -> list[Fusion]:
    return [
        Fusion(k, expansion, semantic, limit)
        for k, expansion, semantic, limit in product(
            RRF_CONSTANTS, WEIGHTS, WEIGHTS, (1, 2, 3)
        )
    ]


def load_expansions(cases: list[Case]) -> dict[str, list[str]]:
    phrases = TypeAdapter(dict[str, list[str]]).validate_json(
        DATA.with_name("luna_expansions.json").read_bytes()
    )
    if set(phrases) != {case.query for case in cases}:
        raise ValueError("Frozen expansions must cover exactly the judged queries")
    for query, alternatives in phrases.items():
        normalized = {" ".join(s.split()).casefold() for s in [query, *alternatives]}
        if (
            len(alternatives) > 3
            or "" in normalized
            or len(normalized) != len(alternatives) + 1
        ):
            raise ValueError(f"Invalid frozen alternatives for {query!r}")
    return phrases


def select_config(scores: dict[Fusion, Metrics]) -> Fusion:
    eligible = [
        c
        for c, m in scores.items()
        if c != LOCAL
        and m["expected_hit_at_10"] == 1
        and (m["false_positive_rate"] or 0)
        <= (scores[BASELINE]["false_positive_rate"] or 0)
    ]
    return max(
        eligible,
        key=lambda c: (
            scores[c]["ndcg_at_5"] or 0,
            scores[c]["recall_at_5"] or 0,
            scores[c]["mrr_at_10"] or 0,
            c == BASELINE,
            -c.limit,
        ),
        default=BASELINE,
    )


def improves_validation(baseline: Metrics, candidate: Metrics) -> bool:
    return (
        (candidate["ndcg_at_5"] or 0) > (baseline["ndcg_at_5"] or 0)
        and (candidate["recall_at_5"] or 0) >= (baseline["recall_at_5"] or 0)
        and (candidate["false_positive_rate"] or 0)
        <= (baseline["false_positive_rate"] or 0)
    )


def rank(
    config: Fusion, original: RankingPair, alternatives: list[RankingPair]
) -> list[str]:
    selected = alternatives[: config.limit]
    # The API preserves local ranking when expansion produces no phrases.
    matches = fuse_rankings(
        *original,
        expansions=selected,
        k=config.k if selected else LOCAL.k,
        expansion_weight=config.expansion_weight,
        semantic_weight=config.semantic_weight if selected else LOCAL.semantic_weight,
    )
    return [match.title for match in matches]


def main(samples: Path | None = None) -> None:
    url, cases, encoder, corpus = prepare_evaluation()
    all_cases = cases["calibration"] + cases["validation"]
    OUTPUT.mkdir(exist_ok=True)
    if samples:
        rounds, usage = load_samples(samples, {case.query for case in all_cases})
        print("Luna", usage)
        (OUTPUT / "robustness_usage.json").write_text(
            json.dumps(usage, indent=2) + "\n", encoding="utf-8"
        )
    else:
        rounds = [load_expansions(all_cases)]

    rows: list[Row] = []
    details: list[Row] = []
    per_run: list[Row] = []
    configs = [LOCAL, *grid()]
    controls = {"local": LOCAL, "baseline": BASELINE}
    if samples:
        controls["single_run_candidate"] = Fusion(k=3, expansion_weight=4.0)
    with create_engine(url).connect() as db:
        for split in ("calibration", "validation"):
            if split == "validation":
                configs = list(dict.fromkeys(controls.values()))
            # Retrieve once per distinct phrase, shared by all rounds and weights.
            texts = dict.fromkeys(
                s
                for batch in rounds
                for case in cases[split]
                for s in [case.query, *batch[case.query]]
            )
            vectors = {s: encoder.encode_query(s) for s in texts}
            tx = db.begin()
            try:
                engine = index_corpus(db, corpus)
                rankings = {s: retrieve(engine, s, v) for s, v in vectors.items()}
            finally:
                tx.rollback()

            scores: dict[Fusion, Metrics] = {}
            for config in configs:
                run_metrics = []
                for run, batch in enumerate(rounds, 1):
                    metrics = []
                    for case in cases[split]:
                        q = case.query
                        titles = rank(
                            config, rankings[q], [rankings[s] for s in batch[q]]
                        )
                        row = measure(case, titles)
                        metrics.append(row)
                        details.append(
                            {
                                "split": split,
                                **asdict(config),
                                **({"run": run} if samples else {}),
                                "query": q,
                                **row,
                                "titles": json.dumps(titles, ensure_ascii=False),
                            }
                        )
                    run_metrics.append(average(metrics))
                    if samples:
                        per_run.append(
                            {
                                "split": split,
                                **asdict(config),
                                "run": run,
                                **run_metrics[-1],
                            }
                        )
                summary = average(run_metrics)
                if samples:
                    summary.update(deviations(run_metrics))
                scores[config] = summary
                rows.append({"split": split, **asdict(config), **summary})
            if split == "calibration":
                controls["selected"] = select_config(scores)
            for label, choice in controls.items():
                print(split, label, choice, scores[choice])

    improved = improves_validation(scores[BASELINE], scores[controls["selected"]])
    print("Validation decision:", "adopt candidate" if improved else "keep baseline")
    prefix = "robustness" if samples else "expansion"
    write_csv(f"{prefix}_results.csv", rows)
    write_csv(f"{prefix}_queries.csv", details)
    if samples:
        write_csv("robustness_rounds.csv", per_run)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--samples", type=Path, help="Replay ten rounds from a JSONL capture"
    )
    main(parser.parse_args().samples)
