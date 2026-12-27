import os
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.api.dependencies import (
    client_repository,
    document_repository,
    document_search_engine,
)
from wealth_api.infrastructure.db.repositories import (
    SQLAlchemyClientRepository,
    SQLAlchemyDocumentRepository,
)
from wealth_api.infrastructure.db.search import PostgresDocumentSearchEngine
from wealth_api.main import app


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Run integration tests with docker compose run --build --rm tests")
    target = make_url(url)
    if target.host not in {"test-db", "localhost", "127.0.0.1"} or not (
        target.database and target.database.endswith("_test")
    ):
        pytest.fail("Expected a disposable local database ending in _test")

    with pytest.MonkeyPatch.context() as env:
        env.setenv("DATABASE_URL", url)
        config = Config("alembic.ini")
        command.upgrade(config, "head")
        command.check(config)

    engine = create_engine(target)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def sessions(test_engine: Engine) -> Iterator[sessionmaker[Session]]:
    # Each request can commit its own savepoint. Roll back the enclosing test.
    with test_engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield sessionmaker(connection, join_transaction_mode="create_savepoint")
        finally:
            transaction.rollback()


@pytest.fixture(scope="session")
def running_api(test_engine: Engine) -> Iterator[TestClient]:
    with TestClient(app) as client:
        yield client


@pytest.fixture
def api(
    sessions: sessionmaker[Session], running_api: TestClient
) -> Iterator[TestClient]:
    app.dependency_overrides[client_repository] = lambda: SQLAlchemyClientRepository(
        sessions
    )
    app.dependency_overrides[document_repository] = lambda: (
        SQLAlchemyDocumentRepository(sessions)
    )
    app.dependency_overrides[document_search_engine] = lambda: (
        PostgresDocumentSearchEngine(sessions)
    )
    try:
        yield running_api
    finally:
        app.dependency_overrides.clear()
