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
) -> list[DocumentMatch]:
    scores: dict[UUID, float] = defaultdict(float)
    matches: dict[UUID, DocumentMatch] = {}

    def add(pair: RankingPair, weight: float) -> None:
        for ranking in pair:
            for rank, match in enumerate(ranking, start=1):
                scores[match.id] += weight / (k + rank)
                # Keep the original excerpt, preferring keyword hits within each pair.
                matches.setdefault(match.id, match)

    add((lexical, semantic), 1.0)
    # All alternatives share the same total weight as the original query.
    if expansions:
        for pair in expansions:
            add(pair, 1 / len(expansions))

    ordered = sorted(matches, key=lambda uid: (-scores[uid], uid))
    return [matches[uid] for uid in ordered[:RESULT_LIMIT]]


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
            seen = {" ".join(query.split()).casefold()}
            for phrase in expander.expand(query):
                phrase = " ".join(phrase.split())
                if phrase and phrase.casefold() not in seen:
                    seen.add(phrase.casefold())
                    alternatives.append((phrase, encoder.encode_query(phrase)))
            status = "applied" if alternatives else "unchanged"
        except Exception as exc:
            logger.warning(
                "Query expansion failed (%s), using original query",
                type(exc).__name__,
            )
            alternatives.clear()

    def retrieve(text: str, vector: list[float]) -> RankingPair:
        lexical = engine.search_lexical(
            text, limit=RANKING_CANDIDATES, client_id=client_id
        )
        semantic = engine.search_semantic(
            vector,
            client_id=client_id,
            candidate_chunks=VECTOR_CANDIDATE_CHUNKS,
            pooling=SEMANTIC_POOLING,
            threshold=SEMANTIC_THRESHOLD,
            limit=RANKING_CANDIDATES,
        )
        return lexical, semantic

    original = retrieve(query, embedding)
    expanded = [retrieve(text, vector) for text, vector in alternatives]
    return DocumentSearchResult(
        fuse_rankings(*original, expansions=expanded), expansion=status
    )
