import logging
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from wealth_api.application.exceptions import InvalidSearchQuery
from wealth_api.application.ports import (
    DocumentEncoder,
    DocumentMatch,
    DocumentSearchEngine,
    Pooling,
)

VECTOR_CANDIDATE_CHUNKS: int | None = None
SEMANTIC_POOLING: Pooling = "max"
SEMANTIC_THRESHOLD = 0.55
RRF_K = 1
RANKING_CANDIDATES = 30
RESULT_LIMIT = 10
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DocumentSearchResult:
    matches: list[DocumentMatch]
    semantic_unavailable: bool = False


def fuse_rankings(
    lexical: list[DocumentMatch], semantic: list[DocumentMatch], *, k: int = RRF_K
) -> list[DocumentMatch]:
    scores: dict[UUID, float] = defaultdict(float)
    matches: dict[UUID, DocumentMatch] = {}
    for ranking in (lexical, semantic):
        for rank, match in enumerate(ranking, start=1):
            scores[match.id] += 1 / (k + rank)
            # Prefer the excerpt containing the search terms when both paths hit.
            matches.setdefault(match.id, match)

    ordered = sorted(matches, key=lambda uid: (-scores[uid], uid))
    return [matches[uid] for uid in ordered[:RESULT_LIMIT]]


def search_documents(
    engine: DocumentSearchEngine,
    encoder: DocumentEncoder,
    query: str,
    *,
    client_id: UUID | None = None,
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
        )

    lexical = engine.search_lexical(
        query, limit=RANKING_CANDIDATES, client_id=client_id
    )
    semantic = engine.search_semantic(
        embedding,
        client_id=client_id,
        candidate_chunks=VECTOR_CANDIDATE_CHUNKS,
        pooling=SEMANTIC_POOLING,
        threshold=SEMANTIC_THRESHOLD,
        limit=RANKING_CANDIDATES,
    )
    return DocumentSearchResult(fuse_rankings(lexical, semantic))
