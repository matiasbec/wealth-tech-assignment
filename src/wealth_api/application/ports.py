from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from wealth_api.domain.models import Client, Document


class ClientRepository(Protocol):
    def add(self, client: Client) -> None: ...
    def search(self, query: str, *, limit: int) -> list[Client]: ...


@dataclass(frozen=True)
class IndexedChunk:
    content: str
    embedding: list[float]


class DocumentEncoder(Protocol):
    def encode(self, content: str) -> list[IndexedChunk]: ...
    def encode_query(self, query: str) -> list[float]: ...


class QueryExpander(Protocol):
    def expand(self, query: str) -> list[str]: ...


class DocumentSummarizer(Protocol):
    def stream(
        self, content: str, *, max_words: int, detailed: bool
    ) -> AsyncGenerator[str, None]: ...


@dataclass(frozen=True)
class DocumentTitle:
    id: UUID
    title: str


class DocumentRepository(Protocol):
    def titles(self, *, offset: int, limit: int) -> list[DocumentTitle]: ...
    def client_exists(self, client_id: UUID) -> bool: ...
    def add(self, document: Document, chunks: list[IndexedChunk]) -> None: ...
    def get(self, document_id: UUID) -> Document | None: ...


@dataclass(frozen=True)
class DocumentMatch:
    id: UUID
    client_id: UUID
    title: str
    snippet: str


type Pooling = int | Literal["max"]


class DocumentSearchEngine(Protocol):
    """Each path returns distinct documents in descending relevance order."""

    def search_lexical(
        self, query: str, *, limit: int, client_id: UUID | None = None
    ) -> list[DocumentMatch]: ...

    def search_semantic(
        self,
        embedding: list[float],
        *,
        client_id: UUID | None = None,
        candidate_chunks: int | None,
        pooling: Pooling,
        threshold: float,
        limit: int,
    ) -> list[DocumentMatch]: ...
