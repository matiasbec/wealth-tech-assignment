from typing import cast

from fastapi import Request

from wealth_api.application.ports import (
    ClientRepository,
    DocumentEncoder,
    DocumentRepository,
    DocumentSearchEngine,
    QueryExpander,
)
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


def document_encoder(request: Request) -> DocumentEncoder:
    return cast(DocumentEncoder, request.app.state.encoder)


def query_expander(request: Request) -> QueryExpander | None:
    return cast(QueryExpander | None, request.app.state.expander)


def document_search_engine() -> DocumentSearchEngine:
    return PostgresDocumentSearchEngine(session_factory())
