from uuid import UUID

from wealth_api.application.ports import DocumentMatch
from wealth_api.application.search import fuse_rankings


def match(i: int, snippet: str = "passage") -> DocumentMatch:
    return DocumentMatch(UUID(int=i), UUID(int=100), "Statement", snippet)


def test_rrf_rewards_agreement_and_prefers_the_lexical_snippet() -> None:
    # Two second places (2/3) outrank either first place (1/2).
    lexical = [match(2), match(3, "keyword")]
    semantic = [match(1), match(3, "paraphrase")]
    assert fuse_rankings(lexical, semantic) == [match(3, "keyword"), match(1), match(2)]
    # With k=0 all three tie, so document IDs decide.
    assert fuse_rankings(lexical, semantic, k=0) == [
        match(1),
        match(2),
        match(3, "keyword"),
    ]


def test_expansions_share_weight_and_preserve_original_snippet() -> None:
    original = match(3, "original")
    results = fuse_rankings(
        [original],
        [],
        expansions=[
            ([match(1)], [match(3, "expanded")]),
            ([match(2)], []),
            ([match(1)], []),
        ],
    )
    assert results == [original, match(1), match(2)]
    # Two equally ranked alternatives together have the weight of one original.
    assert fuse_rankings(
        [match(1)], [], expansions=[([match(2)], []), ([match(2)], [])]
    ) == [match(1), match(2)]


def test_semantic_weight_applies_to_original_and_expanded_rankings() -> None:
    original = ([match(1)], [match(2)])
    expanded = [([match(3)], [match(4)])]
    assert fuse_rankings(*original, expansions=expanded, semantic_weight=2) == [
        match(2),
        match(4),
        match(1),
        match(3),
    ]


def test_rrf_uses_one_based_ranks_and_limits_after_fusion() -> None:
    lexical = [match(i) for i in range(1, 13)]
    # Rank 1 + rank 12 wins. Rank 2 + rank 4 beats rank 1 with k=1.
    semantic = [match(12), match(4)]
    assert fuse_rankings(lexical, semantic) == [
        match(i) for i in (12, 4, 1, 2, 3, 5, 6, 7, 8, 9)
    ]
