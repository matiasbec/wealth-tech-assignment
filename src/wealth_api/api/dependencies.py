from typing import Annotated, cast
from uuid import UUID

from fastapi import Depends, HTTPException, Request

from wealth_api.application.ports import (
    ClientRepository,
    DocumentEncoder,
    DocumentRepository,
    DocumentSearchEngine,
    DocumentSummarizer,
    QueryExpander,
)
from wealth_api.domain.models import Document
from wealth_api.infrastructure.db.repositories import (
    SQLAlchemyClientRepository,
    SQLAlchemyDocumentRepository,
)
from wealth_api.infrastructure.db.search import PostgresDocumentSearchEngine
from wealth_api.infrastructure.db.session import session_factory


def client_repository() -> ClientRepository:
    return SQLAlchemyClientRepository(session_factory())


def document_repository() -> DocumentRepository:
    return SQLAlchemyDocumentRepository(session_factory())


def required_document(
    document_id: UUID,
    repository: Annotated[DocumentRepository, Depends(document_repository)],
) -> Document:
    document = repository.get(document_id)
    if document is None:
        raise HTTPException(404, "Document not found")
    return document


def document_summarizer(request: Request) -> DocumentSummarizer:
    summarizer = request.app.state.summarizer
    if summarizer is None:
        raise HTTPException(503, "Document summaries are not configured")
    return cast(DocumentSummarizer, summarizer)


def document_encoder(request: Request) -> DocumentEncoder:
    return cast(DocumentEncoder, request.app.state.encoder)


def query_expander(request: Request) -> QueryExpander | None:
    return cast(QueryExpander | None, request.app.state.expander)


def document_search_engine() -> DocumentSearchEngine:
    return PostgresDocumentSearchEngine(session_factory())
