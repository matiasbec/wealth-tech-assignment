import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from wealth_api.application.exceptions import InvalidSearchQuery
from wealth_api.application.ports import (
    DocumentEncoder,
    DocumentMatch,
    DocumentSearchEngine,
    Pooling,
    QueryExpander,
)

VECTOR_CANDIDATE_CHUNKS: int | None = None
SEMANTIC_POOLING: Pooling = "max"
SEMANTIC_THRESHOLD = 0.55
RRF_K = 1
RANKING_CANDIDATES = 30
RESULT_LIMIT = 10
logger = logging.getLogger(__name__)


type RankingPair = tuple[list[DocumentMatch], list[DocumentMatch]]
type ExpansionStatus = Literal["applied", "unchanged", "unavailable"]


@dataclass(frozen=True)
class DocumentSearchResult:
    matches: list[DocumentMatch]
    semantic_unavailable: bool = False
    expansion: ExpansionStatus | None = None


def fuse_rankings(
    lexical: list[DocumentMatch],
    semantic: list[DocumentMatch],
    *,
    k: int = RRF_K,
    expansions: list[RankingPair] | None = None,
    expansion_weight: float = 1.0,
    semantic_weight: float = 1.0,
) -> list[DocumentMatch]:
    scores: dict[UUID, float] = defaultdict(float)
    matches: dict[UUID, DocumentMatch] = {}

    def add(pair: RankingPair, weight: float) -> None:
        for ranking, path_weight in zip(pair, (1.0, semantic_weight), strict=True):
            for rank, match in enumerate(ranking, start=1):
                scores[match.id] += weight * path_weight / (k + rank)
                # Keep the original excerpt, preferring keyword hits within each pair.
                matches.setdefault(match.id, match)

    add((lexical, semantic), 1.0)
    # Adding a phrase redistributes the expansion weight across all alternatives.
    if expansions:
        for pair in expansions:
            add(pair, expansion_weight / len(expansions))

    ordered = sorted(matches, key=lambda uid: (-scores[uid], uid))
    return [matches[uid] for uid in ordered[:RESULT_LIMIT]]


def retrieve(
    engine: DocumentSearchEngine,
    text: str,
    vector: list[float],
    *,
    client_id: UUID | None = None,
) -> RankingPair:
    lexical = engine.search_lexical(text, limit=RANKING_CANDIDATES, client_id=client_id)
    semantic = engine.search_semantic(
        vector,
        client_id=client_id,
        candidate_chunks=VECTOR_CANDIDATE_CHUNKS,
        pooling=SEMANTIC_POOLING,
        threshold=SEMANTIC_THRESHOLD,
        limit=RANKING_CANDIDATES,
    )
    return lexical, semantic


def distinct_phrases(query: str, phrases: list[str]) -> list[str]:
    seen = {" ".join(query.split()).casefold()}
    result = []
    for phrase in phrases:
        phrase = " ".join(phrase.split())
        if phrase and phrase.casefold() not in seen:
            seen.add(phrase.casefold())
            result.append(phrase)
    return result


def search_documents(
    engine: DocumentSearchEngine,
    encoder: DocumentEncoder,
    query: str,
    *,
    client_id: UUID | None = None,
    expand: bool = False,
    expander: QueryExpander | None = None,
) -> DocumentSearchResult:
    try:
        embedding = encoder.encode_query(query)
    except InvalidSearchQuery:
        raise
    except Exception as exc:
        logger.warning(
            "Query encoding failed (%s), using lexical search only", type(exc).__name__
        )
        return DocumentSearchResult(
            engine.search_lexical(query, limit=RESULT_LIMIT, client_id=client_id),
            semantic_unavailable=True,
            expansion="unavailable" if expand else None,
        )

    alternatives: list[tuple[str, list[float]]] = []
    status: ExpansionStatus | None = "unavailable" if expand else None
    if expand and expander is not None:
        try:
            for phrase in distinct_phrases(query, expander.expand(query)):
                alternatives.append((phrase, encoder.encode_query(phrase)))
            status = "applied" if alternatives else "unchanged"
        except Exception as exc:
            logger.warning(
                "Query expansion failed (%s), using original query",
                type(exc).__name__,
            )
            alternatives.clear()

    original = retrieve(engine, query, embedding, client_id=client_id)
    expanded = [
        retrieve(engine, text, vector, client_id=client_id)
        for text, vector in alternatives
    ]
    return DocumentSearchResult(
        fuse_rankings(*original, expansions=expanded), expansion=status
    )
