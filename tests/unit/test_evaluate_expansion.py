from uuid import UUID

from pydantic import TypeAdapter
from scripts.evaluate import Case, Metrics
from scripts.evaluate_expansion import (
    BASELINE,
    LOCAL,
    Fusion,
    grid,
    improves_validation,
    load_expansions,
    rank,
    select_config,
)
from scripts.seed import DATA

from wealth_api.application.ports import DocumentMatch
from wealth_api.application.search import RankingPair


def hit(i: int) -> DocumentMatch:
    return DocumentMatch(UUID(int=i), UUID(int=100), str(i), "passage")


def test_frozen_phrases_cover_both_splits_and_include_empty_responses() -> None:
    cases = TypeAdapter(dict[str, list[Case]]).validate_json(
        DATA.with_name("relevance.json").read_bytes()
    )
    phrases = load_expansions(cases["calibration"] + cases["validation"])
    assert len(phrases) == 30
    assert phrases["chocolate cake"] == []
    assert phrases["address proof"][0] == "Utility bill"


def test_grid_includes_expanded_baseline_and_excludes_local_control() -> None:
    configs = grid()
    assert len(configs) == len(set(configs)) == 525
    assert BASELINE in configs
    assert LOCAL not in configs


def test_empty_expansion_preserves_local_weights_and_rrf_constant() -> None:
    original = ([hit(2), hit(3)], [hit(1), hit(3)])
    assert rank(Fusion(k=0, semantic_weight=4), original, []) == ["3", "1", "2"]


def test_prefix_limit_redistributes_weight_only_among_selected_phrases() -> None:
    alternatives: list[RankingPair] = [([hit(2)], []), ([hit(3)], [])]
    original: RankingPair = ([hit(1)], [])
    assert rank(Fusion(expansion_weight=2, limit=1), original, alternatives) == [
        "2",
        "1",
    ]
    assert rank(Fusion(expansion_weight=2), original, alternatives) == ["1", "2", "3"]
    assert rank(LOCAL, original, alternatives) == ["1"]


def test_selection_requires_target_hit_and_no_increase_in_false_positives() -> None:
    base: Metrics = dict(
        ndcg_at_5=0.6,
        recall_at_5=0.5,
        mrr_at_10=0.8,
        false_positive_rate=0.5,
        expected_hit_at_10=1.0,
    )
    better = Fusion(k=2)
    assert (
        select_config(
            {
                BASELINE: base,
                Fusion(k=3): {**base, "ndcg_at_5": 0.9, "expected_hit_at_10": 0.0},
                Fusion(k=4): {**base, "ndcg_at_5": 0.8, "false_positive_rate": 0.75},
                better: {**base, "ndcg_at_5": 0.7},
            }
        )
        == better
    )
    assert select_config({better: base, BASELINE: base}) == BASELINE


def test_adoption_requires_a_validation_gain_without_regressions() -> None:
    base: Metrics = {"ndcg_at_5": 0.6, "recall_at_5": 0.5, "false_positive_rate": 0.5}
    improved: Metrics = {**base, "ndcg_at_5": 0.7}
    assert improves_validation(base, improved)
    assert not improves_validation(base, base)
    assert not improves_validation(base, {**improved, "recall_at_5": 0.4})
    assert not improves_validation(base, {**improved, "false_positive_rate": 0.75})
