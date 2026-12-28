from math import log2

import pytest
from scripts.evaluate import (
    BASELINE,
    Case,
    Config,
    average,
    grid,
    measure,
    select_config,
)


def test_ranking_uses_graded_gain_and_counts_partial_hits() -> None:
    case = Case(query="proof", relevance={"bill": 2, "note": 1, "ad": 0})
    metrics = measure(case, ["ad", "note", "bill"])
    discount = 1 / log2(3)
    assert metrics["ndcg_at_5"] == pytest.approx((discount + 3 / 2) / (3 + discount))
    assert metrics["recall_at_5"] == 1
    assert metrics["mrr_at_10"] == 0.5
    assert metrics["false_positive_rate"] is None


def test_top_ten_check_is_independent_of_top_five() -> None:
    case = Case(query="proof", relevance={"bill": 2}, expected_any=("bill",))
    hits = [str(i) for i in range(10)]
    tenth = measure(case, [*hits[:9], "bill"])
    assert tenth["ndcg_at_5"] == tenth["recall_at_5"] == 0
    assert tenth["mrr_at_10"] == 0.1
    assert tenth["expected_hit_at_10"] == 1
    eleventh = measure(case, [*hits, "bill"])
    assert eleventh["expected_hit_at_10"] == eleventh["mrr_at_10"] == 0


def test_negative_cases_have_a_separate_denominator() -> None:
    positive = Case(query="proof", relevance={"bill": 2})
    negative = Case(query="recipe", relevance={}, expect_empty=True)
    metrics = average(
        [
            measure(positive, ["bill"]),
            measure(positive, []),
            measure(negative, ["bill"]),
            measure(negative, []),
            measure(negative, []),
        ]
    )
    assert metrics["ndcg_at_5"] == metrics["recall_at_5"] == metrics["mrr_at_10"] == 0.5
    assert metrics["false_positive_rate"] == pytest.approx(1 / 3)
    assert metrics["expected_hit_at_10"] is None


def test_grid_contains_baseline_and_unique_configurations() -> None:
    configs = grid()
    assert len(configs) == len(set(configs)) == 601
    assert BASELINE in configs
    assert sum(c.method == "hybrid" for c in configs) == 525


def test_selection_keeps_rrf_constant_when_metrics_tie() -> None:
    scores = average([measure(Case(query="proof", relevance={"bill": 2}), ["bill"])])
    candidates = [
        Config("hybrid", "bge", "max", 0.55, k) for k in (0, 1, 2, 3, 5, 10, 60)
    ]
    assert select_config({c: scores for c in candidates}).rrf_k == 1


def test_selection_breaks_hybrid_ndcg_ties_by_false_positives() -> None:
    candidate = Config("hybrid", "bge", "max", 0.55, 1)
    assert (
        select_config(
            {
                Config("lexical"): {
                    "ndcg_at_5": 1,
                    "false_positive_rate": 0,
                    "recall_at_5": 1,
                    "mrr_at_10": 1,
                },
                BASELINE: {
                    "ndcg_at_5": 0.7,
                    "false_positive_rate": 0.5,
                    "recall_at_5": 1,
                    "mrr_at_10": 1,
                },
                candidate: {
                    "ndcg_at_5": 0.7,
                    "false_positive_rate": 0.25,
                    "recall_at_5": 0.5,
                    "mrr_at_10": 0.5,
                },
            }
        )
        == candidate
    )
