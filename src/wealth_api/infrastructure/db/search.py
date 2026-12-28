from pgvector.sqlalchemy import VECTOR
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.application.ports import DocumentMatch, Pooling

LEXICAL = text("""
    WITH best AS (
        SELECT DISTINCT ON (c.document_id)
            c.document_id, c.id, t.query,
            ts_rank_cd(c.search_vector, t.query) AS score
        FROM document_chunks AS c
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
""")

# The optional shortlist selects parents only. Score every passage of each parent.
CANDIDATES = """
    WHERE c.document_id IN (
        SELECT candidate.document_id
        FROM document_chunks AS candidate
        ORDER BY candidate.embedding <=> :embedding, candidate.document_id, candidate.position
        LIMIT :candidate_chunks
    )
"""

# Weighted pooling remains available for comparison in the evaluation sweep.
WEIGHTED_SCORE = """
    sum(s.similarity * power(s.similarity, :exponent)) OVER doc
    / nullif(sum(power(s.similarity, :exponent)) OVER doc, 0)
"""

SEMANTIC = """
    WITH similarities AS MATERIALIZED (
        SELECT c.id, c.document_id, c.position,
               greatest(0, 1 - (c.embedding <=> :embedding)) AS similarity
        FROM document_chunks AS c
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


class PostgresDocumentSearchEngine:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def search_lexical(self, query: str, *, limit: int) -> list[DocumentMatch]:
        with self.sessions() as session:
            rows = session.execute(LEXICAL, {"query": query, "limit": limit})
            return [DocumentMatch(*row) for row in rows]

    def search_semantic(
        self,
        embedding: list[float],
        *,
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
                    "candidate_chunks": candidate_chunks,
                    "exponent": pooling,
                    "threshold": threshold,
                    "limit": limit,
                },
            )
            return [DocumentMatch(*row) for row in rows]
