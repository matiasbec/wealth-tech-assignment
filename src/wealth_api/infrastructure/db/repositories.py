from uuid import UUID

from psycopg.errors import ForeignKeyViolation, UniqueViolation
from sqlalchemy import case, func, insert, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.application.exceptions import ClientAlreadyExists, ClientNotFound
from wealth_api.application.ports import DocumentTitle, IndexedChunk
from wealth_api.domain.models import Client, Document
from wealth_api.infrastructure.db.tables import (
    CLIENT_IDENTITY_INDEX,
    DOCUMENT_CLIENT_FK,
    ClientRow,
    DocumentChunkRow,
    DocumentRow,
)


class SQLAlchemyClientRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def add(self, client: Client) -> None:
        try:
            with self.sessions.begin() as session:
                session.add(ClientRow.from_domain(client))
        except IntegrityError as exc:
            if (
                isinstance(exc.orig, UniqueViolation)
                and exc.orig.diag.constraint_name == CLIENT_IDENTITY_INDEX
            ):
                raise ClientAlreadyExists from exc
            raise

    def search(self, query: str, *, limit: int) -> list[Client]:
        first = func.lower(ClientRow.first_name)
        last = func.lower(ClientRow.last_name)
        fields = (
            first,
            last,
            first + " " + last,
            func.lower(ClientRow.email),
            func.lower(ClientRow.description),
        )
        term = func.lower(query)
        # strpos treats user input literally, including SQL wildcard characters.
        positions = [func.strpos(field, term) for field in fields]
        rank = case(
            (or_(*(field == term for field in fields)), 0),
            (or_(*(position == 1 for position in positions)), 1),
            else_=2,
        )
        statement = (
            select(ClientRow)
            .where(or_(*(position > 0 for position in positions)))
            .order_by(rank, last, first, ClientRow.id)
            .limit(limit)
        )
        with self.sessions() as session:
            return [row.to_domain() for row in session.scalars(statement)]


class SQLAlchemyDocumentRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def client_exists(self, client_id: UUID) -> bool:
        with self.sessions() as session:
            return (
                session.scalar(select(ClientRow.id).where(ClientRow.id == client_id))
                is not None
            )

    def add(self, document: Document, chunks: list[IndexedChunk]) -> None:
        try:
            with self.sessions.begin() as session:
                session.add(DocumentRow.from_domain(document))
                session.flush()  # Insert the parent before the bulk chunk insert.
                session.execute(
                    insert(DocumentChunkRow),
                    [
                        {
                            "document_id": document.id,
                            "position": position,
                            "content": chunk.content,
                            "embedding": chunk.embedding,
                        }
                        for position, chunk in enumerate(chunks)
                    ],
                )
        except IntegrityError as exc:
            # The client may have disappeared during inference.
            if (
                isinstance(exc.orig, ForeignKeyViolation)
                and exc.orig.diag.constraint_name == DOCUMENT_CLIENT_FK
            ):
                raise ClientNotFound from exc
            raise

    def titles(self, *, offset: int, limit: int) -> list[DocumentTitle]:
        statement = (
            select(DocumentRow.id, DocumentRow.title)
            .order_by(func.lower(DocumentRow.title), DocumentRow.id)
            .offset(offset)
            .limit(limit)
        )
        with self.sessions() as session:
            return [
                DocumentTitle(id, title) for id, title in session.execute(statement)
            ]

    def get(self, document_id: UUID) -> Document | None:
        with self.sessions() as session:
            row = session.get(DocumentRow, document_id)
            return row.to_domain() if row is not None else None
