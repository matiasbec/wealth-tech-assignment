from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.infrastructure.db.tables import ClientRow

CLIENT = {"first_name": "Jane", "last_name": "Doe", "email": "jane@example.com"}


def test_create_client(api: TestClient, sessions: sessionmaker[Session]) -> None:
    payload = {
        **CLIENT,
        "first_name": "  María José  ",
        "description": "Retirement planning",
        "social_links": ["https://example.com/profile", "https://example.com/about"],
    }
    response = api.post("/clients", json=payload)

    assert response.status_code == 201
    result = response.json()
    client_id = UUID(result["id"])
    assert result == {**payload, "id": str(client_id), "first_name": "María José"}

    with sessions() as session:
        row = session.get(ClientRow, client_id)
        assert row is not None
        assert row.first_name == result["first_name"]
        assert row.last_name == result["last_name"]
        assert row.email == result["email"]
        assert row.description == result["description"]
        assert row.social_links == result["social_links"]


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"first_name": "  JANE  "},
        {"last_name": "doe"},
        {"email": "  JANE@EXAMPLE.COM  "},
        {"description": "Different profile", "social_links": ["example.com"]},
    ],
)
def test_duplicate_client_returns_conflict_without_modifying_original(
    api: TestClient, sessions: sessionmaker[Session], changes: dict[str, object]
) -> None:
    first = api.post("/clients", json=CLIENT)
    assert first.status_code == 201

    duplicate = api.post("/clients", json={**CLIENT, **changes})

    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "Client already exists"}
    with sessions() as session:
        row = session.scalars(
            select(ClientRow).where(ClientRow.email == CLIENT["email"])
        ).one()
        assert row.id == UUID(first.json()["id"])
        assert row.description is None
        assert row.social_links == []


@pytest.mark.parametrize(
    ("field", "value"),
    [("first_name", "John"), ("last_name", "Lee"), ("email", "other@example.com")],
)
def test_distinct_clients_can_share_names_or_email(
    api: TestClient, field: str, value: str
) -> None:
    first = api.post("/clients", json=CLIENT)
    second = api.post("/clients", json={**CLIENT, field: value})

    assert first.status_code == second.status_code == 201
    assert first.json()["id"] != second.json()["id"]
    assert first.json()["description"] is None
    assert first.json()["social_links"] == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("first_name", "  "),
        ("last_name", ""),
        ("email", "invalid"),
        ("first_name", "Jane\x00"),
        ("description", "a\x00b"),
        ("social_links", ["https://example.com/\x00"]),
    ],
)
def test_invalid_client_is_not_saved(
    api: TestClient, sessions: sessionmaker[Session], field: str, value: str | list[str]
) -> None:
    count = select(func.count()).select_from(ClientRow)
    with sessions() as session:
        before = session.scalar(count)

    response = api.post("/clients", json={**CLIENT, field: value})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][:2] == ["body", field]
    with sessions() as session:
        assert session.scalar(count) == before
