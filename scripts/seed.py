"""Load synthetic wealth management profiles into the local demo database."""

import argparse
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.api.schemas import ClientCreate, DocumentCreate
from wealth_api.application.clients import create_client
from wealth_api.application.documents import (
    CHUNK_TOKENS,
    OVERLAP_TOKENS,
    create_document,
)
from wealth_api.config import MAX_DOCUMENT_BYTES
from wealth_api.infrastructure.db.repositories import (
    SQLAlchemyClientRepository,
    SQLAlchemyDocumentRepository,
)
from wealth_api.infrastructure.db.session import session_factory
from wealth_api.infrastructure.db.tables import ClientRow, DocumentRow
from wealth_api.infrastructure.embeddings import BgeEncoder

DATA = Path(__file__).parent / "data" / "clients.json"


class DemoClient(ClientCreate):
    documents: list[DocumentCreate]


class EvaluationDocument(DocumentCreate):
    domain: Literal[
        "residence_verification", "income_verification", "portfolio_management"
    ]
    client: ClientCreate


def load_profiles(*, baseline: bool = False) -> list[DemoClient]:
    profiles = TypeAdapter(list[DemoClient]).validate_json(DATA.read_bytes())
    if baseline:
        return profiles

    # The Smiths share an email, so match the complete identity in the fixtures.
    owners = {(p.first_name, p.last_name, p.email): p for p in profiles}
    extra = DATA.with_name("evaluation_documents.json")
    for doc in TypeAdapter(list[EvaluationDocument]).validate_json(extra.read_bytes()):
        client = doc.client
        owner = owners.get((client.first_name, client.last_name, client.email))
        if owner is None:
            raise ValueError(f"Unknown demo client for {doc.title}")
        owner.documents.append(DocumentCreate(title=doc.title, content=doc.content))
    return profiles


def seed(
    sessions: sessionmaker[Session],
    *,
    clients_only: bool = False,
    baseline: bool = False,
) -> tuple[int, int]:
    profiles = load_profiles(baseline=baseline or clients_only)
    clients = SQLAlchemyClientRepository(sessions)
    documents = SQLAlchemyDocumentRepository(sessions)
    encoder = None
    new_clients = new_documents = 0

    for profile in profiles:
        # Match the same composite identity as uq_clients_identity.
        with sessions.begin() as session:
            existing = session.scalars(
                select(ClientRow).where(
                    func.lower(func.btrim(ClientRow.first_name))
                    == func.lower(profile.first_name),
                    func.lower(func.btrim(ClientRow.last_name))
                    == func.lower(profile.last_name),
                    func.lower(func.btrim(ClientRow.email))
                    == func.lower(profile.email),
                )
            ).one_or_none()

            if existing is not None:
                if existing.description != profile.description or (
                    existing.social_links
                    and tuple(existing.social_links) != profile.social_links
                ):
                    print(
                        f"Skipping existing client {existing.id} with different profile data."
                    )
                    continue
                if profile.social_links and not existing.social_links:
                    existing.social_links = list(profile.social_links)
                client_id = existing.id

        if existing is None:
            client = create_client(clients, **profile.model_dump(exclude={"documents"}))
            client_id = client.id
            new_clients += 1

        if clients_only:
            continue

        with sessions() as session:
            titles = set(
                session.scalars(
                    select(DocumentRow.title).where(DocumentRow.client_id == client_id)
                )
            )

        for document in profile.documents:
            # Title uniqueness is a convention of this dataset, not an API rule.
            if document.title in titles:
                continue
            if encoder is None:
                encoder = BgeEncoder(
                    Path("model"), chunk_tokens=CHUNK_TOKENS, overlap=OVERLAP_TOKENS
                )
            create_document(
                documents,
                encoder,
                client_id=client_id,
                title=document.title,
                content=document.content,
                max_content_bytes=MAX_DOCUMENT_BYTES,
            )
            titles.add(document.title)
            new_documents += 1

    return new_clients, new_documents


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--baseline", action="store_true", help="Seed only the original 24 documents."
    )
    scope.add_argument(
        "--clients-only", action="store_true", help="Skip document indexing."
    )
    args = parser.parse_args()
    added_clients, added_documents = seed(
        session_factory(), clients_only=args.clients_only, baseline=args.baseline
    )
    print(f"Created {added_clients} clients and {added_documents} documents.")
