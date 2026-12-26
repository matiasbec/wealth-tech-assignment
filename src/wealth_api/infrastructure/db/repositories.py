from dataclasses import asdict
from uuid import UUID

from psycopg.errors import ForeignKeyViolation, UniqueViolation
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.application.exceptions import ClientAlreadyExists, ClientNotFound
from wealth_api.application.ports import IndexedChunk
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
        row = ClientRow(
            id=client.id,
            first_name=client.first_name,
            last_name=client.last_name,
            email=client.email,
            description=client.description,
            social_links=list(client.social_links),
        )
        try:
            with self.sessions.begin() as session:
                session.add(row)
        except IntegrityError as exc:
            if (
                isinstance(exc.orig, UniqueViolation)
                and exc.orig.diag.constraint_name == CLIENT_IDENTITY_INDEX
            ):
                raise ClientAlreadyExists from exc
            raise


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
                session.execute(insert(DocumentRow), [asdict(document)])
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

    def get(self, document_id: UUID) -> Document | None:
        with self.sessions() as session:
            row = session.get(DocumentRow, document_id)
            if row is None:
                return None
            return Document(
                row.id, row.client_id, row.title, row.content, row.created_at
            )
