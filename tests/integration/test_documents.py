import json
from datetime import datetime
from uuid import UUID, uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.api.dependencies import document_encoder
from wealth_api.application.ports import IndexedChunk
from wealth_api.config import MAX_DOCUMENT_BYTES
from wealth_api.infrastructure.db.tables import DocumentChunkRow, DocumentRow
from wealth_api.main import app


@pytest.fixture
def client_id(api: TestClient) -> str:
    response = api.post(
        "/clients",
        json={"first_name": "Jane", "last_name": "Doe", "email": "jane@example.com"},
    )
    assert response.status_code == 201
    return str(response.json()["id"])


def test_round_trip_and_repeated_uploads(
    api: TestClient, client_id: str, sessions: sessionmaker[Session]
) -> None:
    data = {"title": "  Résumé  ", "content": "  María José\r\nPaid the bills.\n東京  "}
    path = f"/clients/{client_id}/documents"
    first = api.post(path, json=data)
    second = api.post(path, json=data)
    assert first.status_code == second.status_code == 201
    saved = first.json()
    assert saved["id"] != second.json()["id"]
    assert saved["client_id"] == client_id
    assert datetime.fromisoformat(saved["created_at"]).tzinfo is not None
    assert saved["content"] == data["content"]
    assert saved["title"] == data["title"]
    assert api.get(f"/documents/{saved['id']}").json() == saved

    with sessions.begin() as session:
        chunks = select(DocumentChunkRow).where(
            DocumentChunkRow.document_id == UUID(saved["id"])
        )
        row = session.scalars(chunks).one()
        assert row.position == 0
        assert row.content == data["content"].strip()
        assert len(row.embedding) == 384
        assert np.linalg.norm(row.embedding) == pytest.approx(1.0)
        assert "'bill'" in row.search_vector
        session.execute(delete(DocumentRow).where(DocumentRow.id == UUID(saved["id"])))
        assert not session.scalars(chunks).all()


def test_real_windows_include_late_evidence(
    api: TestClient, sessions: sessionmaker[Session], client_id: str
) -> None:
    # "fund" is one BGE token. The second window starts at token 225.
    content = "fund " * 256 + "bill"
    response = api.post(
        f"/clients/{client_id}/documents", json={"title": "A", "content": content}
    )
    assert response.status_code == 201
    with sessions() as session:
        rows = session.scalars(
            select(DocumentChunkRow)
            .where(DocumentChunkRow.document_id == UUID(response.json()["id"]))
            .order_by(DocumentChunkRow.position)
        ).all()
        assert [row.position for row in rows] == [0, 1]
        assert rows[0].content == ("fund " * 256).strip()
        assert rows[1].content == "fund " * 32 + "bill"
        assert not np.allclose(rows[0].embedding, rows[1].embedding)


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [("address proof", 0), ("proof of residence", 0), ("income verification", 2)],
)
def test_english_embeddings_rank_relevant_passage_first(
    api: TestClient,
    sessions: sessionmaker[Session],
    client_id: str,
    phrase: str,
    expected: int,
) -> None:
    ids = []
    for text in (
        "Utility bill for the customer's home, showing their name and street address.",
        "Please update the email address for account notifications.",
        "A payslip including salary, taxes and net pay.",
    ):
        response = api.post(
            f"/clients/{client_id}/documents", json={"title": "A", "content": text}
        )
        assert response.status_code == 201
        ids.append(UUID(response.json()["id"]))
    # Contextualize all short queries alike. This probes the stored vectors
    # directly, independently of any later keyword ranking.
    query = app.state.encoder.encode(f"A document for {phrase}")[0].embedding
    with sessions() as session:
        distance = DocumentChunkRow.embedding.cosine_distance(query)
        ranked = session.scalars(
            select(DocumentChunkRow.document_id)
            .where(DocumentChunkRow.document_id.in_(ids))
            .order_by(distance)
        ).all()
        assert ranked[0] == ids[expected]


class StubEncoder:
    calls = 0

    def encode(self, content: str) -> list[IndexedChunk]:
        self.calls += 1
        return [IndexedChunk(content[:20], [1.0] * 384)]


@pytest.fixture
def stub(api: TestClient) -> StubEncoder:
    encoder = StubEncoder()
    app.dependency_overrides[document_encoder] = lambda: encoder
    return encoder


def count_documents(sessions: sessionmaker[Session]) -> tuple[int, int]:
    with sessions() as session:
        return (
            session.scalar(select(func.count()).select_from(DocumentRow)) or 0,
            session.scalar(select(func.count()).select_from(DocumentChunkRow)) or 0,
        )


def test_upload_limit_in_openapi(api: TestClient) -> None:
    schema = api.get("/openapi.json").json()
    models = schema["components"]["schemas"]
    upload = schema["paths"]["/clients/{client_id}/documents"]["post"]
    limit = f"{MAX_DOCUMENT_BYTES:,} UTF-8 bytes"
    assert limit in models["DocumentCreate"]["properties"]["content"]["description"]
    assert limit in upload["responses"]["413"]["description"]
    assert (
        limit not in models["DocumentResponse"]["properties"]["content"]["description"]
    )


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_content_limit_after_json_decoding(
    api: TestClient,
    client_id: str,
    stub: StubEncoder,
    sessions: sessionmaker[Session],
    offset: int,
) -> None:
    size = MAX_DOCUMENT_BYTES + offset
    before = count_documents(sessions)
    content = "é\n" + "a" * (size - 3)
    data = json.dumps({"title": "A", "content": content}, ensure_ascii=True)
    response = api.post(
        f"/clients/{client_id}/documents",
        content=data,
        headers={"Content-Type": "application/json"},
    )
    if offset > 0:
        assert response.status_code == 413
        assert response.json() == {
            "detail": f"Content exceeds {MAX_DOCUMENT_BYTES:,} UTF-8 bytes"
        }
        assert stub.calls == 0
        assert count_documents(sessions) == before
    else:
        assert response.status_code == 201
        assert response.json()["content"] == content
        assert stub.calls == 1


def test_missing_client_and_document(api: TestClient, stub: StubEncoder) -> None:
    result = api.post(
        f"/clients/{uuid4()}/documents", json={"title": "A", "content": "B"}
    )
    assert result.status_code == 404
    assert stub.calls == 0
    assert api.get(f"/documents/{uuid4()}").status_code == 404


@pytest.mark.parametrize(
    "data",
    [
        {"title": " ", "content": "hi"},
        {"title": "A", "content": "\n\t"},
        {"title": "A", "content": "x\u0000y"},
        {"title": "A"},
        {"content": "hi"},
    ],
)
def test_invalid_document(
    api: TestClient, client_id: str, stub: StubEncoder, data: dict[str, str]
) -> None:
    assert api.post(f"/clients/{client_id}/documents", json=data).status_code == 422
    assert stub.calls == 0


def test_encoder_failure_is_safe(
    api: TestClient, client_id: str, sessions: sessionmaker[Session]
) -> None:
    class BrokenEncoder:
        def encode(self, content: str) -> list[IndexedChunk]:
            raise RuntimeError("sensitive details")

    before = count_documents(sessions)
    app.dependency_overrides[document_encoder] = BrokenEncoder
    result = api.post(
        f"/clients/{client_id}/documents", json={"title": "A", "content": "hello"}
    )
    assert result.status_code == 500
    assert result.json() == {"detail": "The document could not be indexed."}
    assert count_documents(sessions) == before


def test_invalid_second_vector_rolls_back_document(
    api: TestClient, sessions: sessionmaker[Session], client_id: str
) -> None:
    class InvalidDimensions:
        def encode(self, content: str) -> list[IndexedChunk]:
            return [IndexedChunk("one", [1.0] * 384), IndexedChunk("two", [1.0])]

    before = count_documents(sessions)
    app.dependency_overrides[document_encoder] = InvalidDimensions
    with pytest.raises(StatementError, match="dimensions"):
        api.post(
            f"/clients/{client_id}/documents", json={"title": "A", "content": "one two"}
        )
    assert count_documents(sessions) == before
