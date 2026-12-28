from uuid import UUID

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.application.ports import DocumentMatch, Pooling

# Apply the same scope before scoring and before any optional chunk shortlist.
SCOPED_CHUNKS = """
    WITH scoped_chunks AS NOT MATERIALIZED (
        SELECT c.*
        FROM document_chunks AS c
        WHERE CAST(:client_id AS uuid) IS NULL
           OR c.document_id IN (SELECT id FROM documents WHERE client_id = :client_id)
    ),
"""

LEXICAL = text(
    SCOPED_CHUNKS
    + """
    best AS (
        SELECT DISTINCT ON (c.document_id)
            c.document_id, c.id, t.query,
            ts_rank_cd(c.search_vector, t.query) AS score
        FROM scoped_chunks AS c
        CROSS JOIN plainto_tsquery('english', :query) AS t(query)
        WHERE c.search_vector @@ t.query
        ORDER BY c.document_id, score DESC, c.position
    )
    SELECT d.id, d.client_id, d.title,
           left(ts_headline('english', c.content, b.query,
                'StartSel="", StopSel="", MaxFragments=1, MinWords=12, MaxWords=36'), 300)
    FROM best AS b
    JOIN documents AS d ON d.id = b.document_id
    JOIN document_chunks AS c ON c.id = b.id
    ORDER BY b.score DESC, d.id
    LIMIT :limit
"""
)

# The optional shortlist selects parents only. Score every passage of each parent.
CANDIDATES = """
    WHERE c.document_id IN (
        SELECT candidate.document_id
        FROM scoped_chunks AS candidate
        ORDER BY candidate.embedding <=> :embedding, candidate.document_id, candidate.position
        LIMIT :candidate_chunks
    )
"""

# Weighted pooling remains available for comparison in the evaluation sweep.
WEIGHTED_SCORE = """
    sum(s.similarity * power(s.similarity, :exponent)) OVER doc
    / nullif(sum(power(s.similarity, :exponent)) OVER doc, 0)
"""

SEMANTIC = (
    SCOPED_CHUNKS
    + """
    similarities AS MATERIALIZED (
        SELECT c.id, c.document_id, c.position,
               greatest(0, 1 - (c.embedding <=> :embedding)) AS similarity
        FROM scoped_chunks AS c
        {candidates}
    ), best AS (
        SELECT DISTINCT ON (s.document_id)
            s.document_id, s.id, {score} AS score
        FROM similarities AS s
        WINDOW doc AS (PARTITION BY s.document_id)
        ORDER BY s.document_id, s.similarity DESC, s.position
    )
    SELECT d.id, d.client_id, d.title, left(c.content, 300)
    FROM best AS b
    JOIN documents AS d ON d.id = b.document_id
    JOIN document_chunks AS c ON c.id = b.id
    WHERE b.score >= :threshold
    ORDER BY b.score DESC, d.id
    LIMIT :limit
"""
)


class PostgresDocumentSearchEngine:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def search_lexical(
        self, query: str, *, limit: int, client_id: UUID | None = None
    ) -> list[DocumentMatch]:
        with self.sessions() as session:
            rows = session.execute(
                LEXICAL, {"query": query, "limit": limit, "client_id": client_id}
            )
            return [DocumentMatch(*row) for row in rows]

    def search_semantic(
        self,
        embedding: list[float],
        *,
        client_id: UUID | None = None,
        candidate_chunks: int | None,
        pooling: Pooling,
        threshold: float,
        limit: int,
    ) -> list[DocumentMatch]:
        sql = SEMANTIC.format(
            candidates=CANDIDATES if candidate_chunks is not None else "",
            score="s.similarity" if pooling == "max" else WEIGHTED_SCORE,
        )
        statement = text(sql).bindparams(bindparam("embedding", type_=VECTOR(384)))
        with self.sessions() as session:
            rows = session.execute(
                statement,
                {
                    "embedding": embedding,
                    "client_id": client_id,
                    "candidate_chunks": candidate_chunks,
                    "exponent": pooling,
                    "threshold": threshold,
                    "limit": limit,
                },
            )
            return [DocumentMatch(*row) for row in rows]
