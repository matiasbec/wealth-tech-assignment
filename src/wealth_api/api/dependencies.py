from wealth_api.application.ports import ClientRepository
from wealth_api.infrastructure.db.repositories import SQLAlchemyClientRepository
from wealth_api.infrastructure.db.session import session_factory


def client_repository() -> ClientRepository:
    return SQLAlchemyClientRepository(session_factory())
