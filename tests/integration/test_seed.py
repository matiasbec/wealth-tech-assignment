from collections import Counter
from unittest.mock import patch

from fastapi.testclient import TestClient
from scripts.seed import seed
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.infrastructure.db.tables import ClientRow, DocumentChunkRow, DocumentRow


def test_seed_in_stages_and_repeat_without_inference(
    api: TestClient, sessions: sessionmaker[Session]
) -> None:
    with patch("scripts.seed.BgeEncoder") as encoder:
        assert seed(sessions, clients_only=True) == (12, 0)
        assert seed(sessions, clients_only=True) == (0, 0)
        encoder.assert_not_called()

    with sessions() as session:
        client_ids = set(session.scalars(select(ClientRow.id)))
        assert len(client_ids) == 12
        assert session.scalar(select(func.count()).select_from(DocumentRow)) == 0

    hits = api.get("/search", params={"q": "NevisWealth", "type": "client"}).json()
    assert [hit["email"] for hit in hits] == ["john.doe@neviswealth.com"]
    household = api.get(
        "/search", params={"q": "smith.household@example.com", "type": "client"}
    ).json()
    assert [hit["first_name"] for hit in household] == ["Daniel", "Emma"]

    assert seed(sessions, baseline=True) == (0, 24)
    assert seed(sessions) == (0, 66)
    with sessions() as session:
        docs = {
            doc_id: owner
            for doc_id, owner in session.execute(
                select(DocumentRow.id, DocumentRow.client_id)
            )
        }
        assert len(docs) == 90
        assert len(set(session.scalars(select(DocumentRow.title)))) == 90
        assert set(docs.values()) == client_ids
        chunks = set(session.scalars(select(DocumentChunkRow.id)))
        sizes = Counter(session.scalars(select(DocumentChunkRow.document_id)))
        assert set(sizes) == set(docs)
        assert sum(n == 1 for n in sizes.values()) == 45
        assert sum(2 <= n <= 4 for n in sizes.values()) == 30
        assert sum(5 <= n <= 10 for n in sizes.values()) == 15
        for name, title in [
            ("Emma", "September water statement"),
            ("Daniel", "Leaving statement"),
        ]:
            assert (
                session.scalar(
                    select(ClientRow.first_name)
                    .join(DocumentRow, DocumentRow.client_id == ClientRow.id)
                    .where(DocumentRow.title == title)
                )
                == name
            )

    with patch("scripts.seed.BgeEncoder") as encoder:
        assert seed(sessions) == (0, 0)
        encoder.assert_not_called()

    with sessions() as session:
        assert set(session.scalars(select(ClientRow.id))) == client_ids
        assert set(session.scalars(select(DocumentRow.id))) == set(docs)
        assert set(session.scalars(select(DocumentChunkRow.id))) == chunks

    with sessions.begin() as session:
        session.execute(delete(DocumentRow).where(DocumentRow.id == next(iter(docs))))
    assert seed(sessions) == (0, 1)


def test_seed_respects_existing_profiles(
    api: TestClient, sessions: sessionmaker[Session]
) -> None:
    personal = api.post(
        "/clients",
        json={
            "first_name": "JOHN",
            "last_name": "Doe",
            "email": "John.Doe@neviswealth.com",
            "description": "Manually created",
        },
    )
    assert personal.status_code == 201
    # All seven documents for the conflicting profile must be skipped.
    assert seed(sessions) == (11, 83)
    with sessions() as session:
        original = session.scalars(
            select(ClientRow).where(ClientRow.first_name == "JOHN")
        ).one()
        assert str(original.id) == personal.json()["id"]
        assert original.description == "Manually created"
        assert original.social_links == []
        assert (
            session.scalar(
                select(DocumentRow.id).where(DocumentRow.client_id == original.id)
            )
            is None
        )


def test_seed_backfills_empty_links_and_preserves_custom_links(
    api: TestClient, sessions: sessionmaker[Session]
) -> None:
    seed(sessions, clients_only=True)
    custom = ["https://example.org/custom"]
    with sessions.begin() as session:
        john = session.scalars(
            select(ClientRow).where(ClientRow.first_name == "John")
        ).one()
        sophia = session.scalars(
            select(ClientRow).where(ClientRow.first_name == "Sophia")
        ).one()
        expected = john.social_links
        assert len(expected) == 2
        john.social_links = []
        sophia.social_links = custom

    for _ in range(2):
        assert seed(sessions, clients_only=True) == (0, 0)

    def search(q: str) -> list[dict[str, object]]:
        result = api.get("/search", params={"q": q, "type": "client"})
        assert result.status_code == 200
        return list(result.json())

    assert search("NevisWealth")[0]["social_links"] == expected
    assert search("Sophia")[0]["social_links"] == custom
    assert search("network.example.com") == []
