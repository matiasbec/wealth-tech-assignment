from psycopg.errors import UniqueViolation
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.application.ports import ClientAlreadyExists
from wealth_api.domain.models import Client
from wealth_api.infrastructure.db.tables import CLIENT_IDENTITY_INDEX, ClientRow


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
