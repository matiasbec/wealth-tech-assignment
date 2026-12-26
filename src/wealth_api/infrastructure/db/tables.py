from datetime import datetime
from typing import Self
from uuid import UUID, uuid4

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    ARRAY,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from wealth_api.domain.models import Client, Document

CLIENT_IDENTITY_INDEX = "uq_clients_identity"


class Base(DeclarativeBase):
    pass


class ClientRow(Base):
    __tablename__ = "clients"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    first_name: Mapped[str] = mapped_column(Text)
    last_name: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    social_links: Mapped[list[str]] = mapped_column(ARRAY(Text))

    __table_args__ = (
        Index(
            CLIENT_IDENTITY_INDEX,
            func.lower(func.btrim(first_name)),
            func.lower(func.btrim(last_name)),
            func.lower(func.btrim(email)),
            unique=True,
        ),
    )

    @classmethod
    def from_domain(cls, client: Client) -> Self:
        return cls(
            id=client.id,
            first_name=client.first_name,
            last_name=client.last_name,
            email=client.email,
            description=client.description,
            social_links=list(client.social_links),
        )

    def to_domain(self) -> Client:
        return Client(
            id=self.id,
            first_name=self.first_name,
            last_name=self.last_name,
            email=self.email,
            description=self.description,
            social_links=tuple(self.social_links),
        )


DOCUMENT_CLIENT_FK = "fk_documents_client"


class DocumentRow(Base):
    __tablename__ = "documents"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    client_id: Mapped[UUID] = mapped_column(
        ForeignKey("clients.id", name=DOCUMENT_CLIENT_FK)
    )
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    @classmethod
    def from_domain(cls, document: Document) -> Self:
        return cls(
            id=document.id,
            client_id=document.client_id,
            title=document.title,
            content=document.content,
            created_at=document.created_at,
        )

    def to_domain(self) -> Document:
        return Document(
            id=self.id,
            client_id=self.client_id,
            title=self.title,
            content=self.content,
            created_at=self.created_at,
        )


class DocumentChunkRow(Base):
    __tablename__ = "document_chunks"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE")
    )
    position: Mapped[int]
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(384))
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', content)", persisted=True)
    )

    __table_args__ = (
        UniqueConstraint("document_id", "position", name="uq_document_chunk_position"),
        Index("ix_document_chunks_fts", "search_vector", postgresql_using="gin"),
    )
