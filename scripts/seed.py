"""Load synthetic wealth management profiles into the local demo database."""

import argparse
from pathlib import Path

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


def seed(
    sessions: sessionmaker[Session], *, clients_only: bool = False
) -> tuple[int, int]:
    profiles = TypeAdapter(list[DemoClient]).validate_json(DATA.read_bytes())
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
            )
            titles.add(document.title)
            new_documents += 1

    return new_clients, new_documents


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--clients-only", action="store_true", help="Skip document indexing."
    )
    args = parser.parse_args()
    added_clients, added_documents = seed(
        session_factory(), clients_only=args.clients_only
    )
    print(f"Created {added_clients} clients and {added_documents} documents.")
