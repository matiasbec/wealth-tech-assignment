from unittest.mock import Mock, patch
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from scripts.seed import seed
from sqlalchemy.orm import Session, sessionmaker

from wealth_api.application.ports import IndexedChunk, Pooling
from wealth_api.infrastructure.db.search import PostgresDocumentSearchEngine
from wealth_api.main import app


@pytest.fixture
def owner(api: TestClient) -> str:
    response = api.post(
        "/clients",
        json={
            "first_name": "Jane",
            "last_name": "Doe",
            "email": "jane@example.com",
            "description": "Pension advice",
        },
    )
    assert response.status_code == 201
    return str(response.json()["id"])


def upload(api: TestClient, owner: str, content: str) -> str:
    response = api.post(
        f"/clients/{owner}/documents", json={"title": "Statement", "content": content}
    )
    assert response.status_code == 201
    return str(response.json()["id"])


def test_mixed_results_and_document_round_trip(api: TestClient, owner: str) -> None:
    text = "  Pension contributions for Jos\u00e9.\r\nAnnual review.  "
    doc = upload(api, owner, text)
    expected = {
        "type": "document",
        "id": doc,
        "client_id": owner,
        "title": "Statement",
        "url": f"/documents/{doc}",
    }
    hits = api.get("/search", params={"q": "pension"}).json()
    assert [h["id"] for h in hits] == [owner, doc]
    assert hits == api.get("/search", params={"q": "pension", "type": "all"}).json()
    result = api.get("/search", params={"q": "pension", "type": "document"})
    assert result.status_code == 200
    assert result.json() == hits[1:]
    hit = hits[1]
    assert "Pension" in hit["snippet"]
    assert hit == {**expected, "snippet": hit["snippet"]}
    assert api.get(hit["url"]).json()["content"] == text


@pytest.mark.parametrize("scope", [None, "all", "client"])
def test_client_filter_requires_document_search(
    api: TestClient, owner: str, scope: str | None
) -> None:
    params = {"q": "pension", "client_id": owner}
    if scope is not None:
        params["type"] = scope
    with patch.object(app.state.encoder, "encode_query") as encode:
        response = api.get("/search", params=params)
        encode.assert_not_called()
    assert response.status_code == 422
    assert "client_id requires type=document" in response.json()["detail"][0]["msg"]


def test_unknown_and_invalid_client_filters(api: TestClient, owner: str) -> None:
    upload(api, owner, "Pension contributions")
    params = {"q": "pension", "type": "document"}
    unknown = api.get("/search", params={**params, "client_id": str(UUID(int=0))})
    assert unknown.status_code == 200
    assert unknown.json() == []
    for value in ("", "not-a-uuid"):
        response = api.get("/search", params={**params, "client_id": value})
        assert response.status_code == 422


def test_client_filter_precedes_candidate_limits_and_survives_fallback(
    api: TestClient, owner: str, sessions: sessionmaker[Session]
) -> None:
    # A shared email must not expand the scope beyond the selected UUID.
    other = api.post(
        "/clients",
        json={"first_name": "John", "last_name": "Doe", "email": "jane@example.com"},
    ).json()["id"]

    def index(client: str, text: str, similarity: float) -> str:
        vector = [similarity, (1 - similarity**2) ** 0.5] + [0.0] * 382
        with patch.object(
            app.state.encoder, "encode", return_value=[IndexedChunk(text, vector)]
        ):
            return upload(api, client, text)

    lexical = index(owner, "pension", 0.0)
    semantic = index(owner, "retirement", 0.8)
    # Stronger hits from a different client would exhaust both global lists.
    for _ in range(30):
        index(other, "pension pension pension", 1.0)

    query = [1.0] + [0.0] * 383
    params = {"q": "pension", "type": "document", "client_id": owner}
    with patch.object(app.state.encoder, "encode_query", return_value=query):
        response = api.get("/search", params=params)
    assert response.status_code == 200
    assert sorted(hit["id"] for hit in response.json()) == sorted([lexical, semantic])
    assert all(hit["client_id"] == owner for hit in response.json())

    shortlist = PostgresDocumentSearchEngine(sessions).search_semantic(
        query,
        client_id=UUID(owner),
        candidate_chunks=1,
        pooling="max",
        threshold=0.55,
        limit=1,
    )
    assert [hit.id for hit in shortlist] == [UUID(semantic)]

    with patch.object(app.state.encoder, "encode_query", side_effect=RuntimeError):
        degraded = api.get("/search", params=params)
    assert degraded.status_code == 200
    assert degraded.headers["Search-Degraded"] == "semantic"
    assert [hit["id"] for hit in degraded.json()] == [lexical]


def test_expansion_is_opt_in_and_keeps_the_client_filter(
    api: TestClient, owner: str
) -> None:
    expander = Mock()
    expander.expand.return_value = ["utility bill", "Utility   bill", "ADDRESS PROOF"]
    with patch.object(app.state, "expander", expander):
        other = api.post(
            "/clients",
            json={
                "first_name": "Sam",
                "last_name": "Smith",
                "email": "sam@example.com",
            },
        ).json()["id"]
        bill = upload(api, owner, "Utility bill for the home")
        upload(api, other, "Utility bill for another client")
        params = {"q": "address proof", "type": "document", "client_id": owner}
        local = api.get("/search", params=params)
        assert "Search-Expansion" not in local.headers
        api.get("/search", params={"q": "Jane", "type": "client", "expand": True})
        invalid = api.get("/search", params={"q": "fund " * 257, "expand": True})
        assert invalid.status_code == 422
        expander.expand.assert_not_called()
        # Force keyword-only matches so the generated phrase must retrieve the bill.
        with patch.object(
            app.state.encoder, "encode_query", return_value=[1.0] + [0.0] * 383
        ) as encode:
            response = api.get("/search", params={**params, "expand": True})
        assert [c.args[0] for c in encode.call_args_list] == [
            "address proof",
            "utility bill",
        ]
        expander.expand.assert_called_once_with("address proof")
        assert response.headers["Search-Expansion"] == "applied"
        assert [hit["id"] for hit in response.json()] == [bill]


def test_expansion_falls_back_to_original_search(
    api: TestClient, owner: str, caplog: pytest.LogCaptureFixture
) -> None:
    upload(api, owner, "Pension statement.")
    local = api.get("/search", params={"q": "pension"}).json()
    assert len(local) == 2
    empty = Mock()
    empty.expand.return_value = []
    failing = Mock()
    failing.expand.side_effect = TimeoutError("private details")
    for expander, status in [
        (None, "unavailable"),
        (empty, "unchanged"),
        (failing, "unavailable"),
    ]:
        with patch.object(app.state, "expander", expander):
            response = api.get("/search", params={"q": "pension", "expand": True})
        assert response.status_code == 200
        assert response.headers["Search-Expansion"] == status
        assert response.json() == local
    assert "private details" not in caplog.text


def test_semantic_search_with_real_model_and_baseline_seed(
    api: TestClient, sessions: sessionmaker[Session]
) -> None:
    seed(sessions, baseline=True)
    engine = PostgresDocumentSearchEngine(sessions)
    for query, title in [
        ("household electricity expenses", "June utility statement"),
        ("income verification", "May payroll statement"),
    ]:
        assert engine.search_lexical(query, limit=30) == []
        hits = api.get("/search", params={"q": query, "type": "document"}).json()
        assert title in [hit["title"] for hit in hits]
    assert api.get("/search", params={"q": "chocolate cake"}).json() == []
    hits = api.get("/search", params={"q": "asset allocation"}).json()
    docs = [h for h in hits if h["type"] == "document"]
    assert docs[0]["title"] == "Portfolio review minutes"
    assert len({d["id"] for d in docs}) == len(docs)


@pytest.mark.parametrize("query", ["address proof", "proof of residence"])
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="The calibrated BGE scores for the June bill fall below 0.55",
)
def test_residence_queries_find_a_utility_bill(
    api: TestClient, sessions: sessionmaker[Session], query: str
) -> None:
    seed(sessions, baseline=True)
    response = api.get("/search", params={"q": query, "type": "document"})
    response.raise_for_status()
    assert "June utility statement" in [hit["title"] for hit in response.json()]


def test_search_with_full_seed(
    api: TestClient, sessions: sessionmaker[Session]
) -> None:
    assert seed(sessions) == (12, 90)
    for query, expected in [
        ("utility bill", {"June utility statement", "September water statement"}),
        ("income verification", {"Employer payment register"}),
        ("asset allocation", {"Portfolio review minutes"}),
    ]:
        response = api.get("/search", params={"q": query, "type": "document"})
        assert response.status_code == 200
        assert "Search-Degraded" not in response.headers
        hits = response.json()
        assert expected <= {hit["title"] for hit in hits}
        assert len(hits) == len({hit["id"] for hit in hits}) <= 10
    assert api.get("/search", params={"q": "chocolate cake"}).json() == []

    # Replay a real expansion offline. This tests retrieval, not LLM consistency.
    expander = Mock()
    expander.expand.return_value = [
        "utility bill",
        "bank statement address",
        "tenancy agreement",
    ]
    with patch.object(app.state, "expander", expander):
        expanded = api.get(
            "/search",
            params={"q": "address proof", "type": "document", "expand": True},
        )
    assert expanded.headers["Search-Expansion"] == "applied"
    assert {"June utility statement", "September water statement"} <= {
        hit["title"] for hit in expanded.json()
    }


def test_lexical_hit_near_end_survives_semantic_cutoff(
    api: TestClient, owner: str
) -> None:
    doc = upload(api, owner, "fund " * 850 + "Distributions to beneficiaries.")
    with patch.object(
        app.state.encoder, "encode_query", return_value=[1.0] + [0.0] * 383
    ):
        hits = api.get(
            "/search", params={"q": "beneficiary", "type": "document"}
        ).json()
    assert [hit["id"] for hit in hits] == [doc]
    assert "beneficiaries" in hits[0]["snippet"]
    assert len(hits[0]["snippet"]) <= 300


def test_query_instruction_is_applied_once_and_only_to_queries(api: TestClient) -> None:
    encoder = app.state.encoder
    text = "income verification"
    instructed = encoder.encode(
        "Represent this sentence for searching relevant passages: " + text
    )
    assert encoder.encode_query(text) == pytest.approx(instructed[0].embedding)
    assert encoder.encode_query(text, prefix="") == pytest.approx(
        encoder.encode(text)[0].embedding
    )


def test_query_token_limit(api: TestClient) -> None:
    assert api.get("/search", params={"q": "fund " * 256}).status_code == 200
    query = "fund " * 257
    assert api.get("/search", params={"q": query}).status_code == 422
    assert api.get("/search", params={"q": query, "type": "client"}).status_code == 200


def test_query_encoder_failure_preserves_lexical_and_client_matches(
    api: TestClient, owner: str, caplog: pytest.LogCaptureFixture
) -> None:
    doc = upload(api, owner, "Pension contributions for the current year.")
    with (
        patch.object(
            app.state.encoder,
            "encode_query",
            side_effect=RuntimeError("sensitive detail"),
        ),
        patch.object(PostgresDocumentSearchEngine, "search_semantic") as semantic,
    ):
        mixed = api.get("/search", params={"q": "pension"})
        docs = api.get("/search", params={"q": "pension", "type": "document"})
        empty = api.get("/search", params={"q": "orchid", "type": "document"})
        clients = api.get("/search", params={"q": "pension", "type": "client"})
        semantic.assert_not_called()

    for response in (mixed, docs, empty):
        assert response.status_code == 200
        assert response.headers["Search-Degraded"] == "semantic"
    assert [hit["id"] for hit in mixed.json()] == [owner, doc]
    assert docs.json() == mixed.json()[1:]
    assert empty.json() == []
    assert clients.json() == mixed.json()[:1]
    assert "Search-Degraded" not in clients.headers
    assert "using lexical search only" in caplog.text
    assert "sensitive detail" not in caplog.text

    recovered = api.get("/search", params={"q": "pension"})
    assert recovered.status_code == 200
    assert "Search-Degraded" not in recovered.headers


def test_weighting_and_shortlist_rescore_whole_documents(
    api: TestClient, owner: str, sessions: sessionmaker[Session]
) -> None:
    def index(*values: float) -> UUID:
        chunks = [
            IndexedChunk(f"similarity {s}", [s, (1 - s * s) ** 0.5] + [0.0] * 382)
            for s in values
        ]
        with patch.object(app.state.encoder, "encode", return_value=chunks):
            return UUID(upload(api, owner, "Test content"))

    # The weak passage lowers 1.0 to 0.9, while negative similarities contribute zero.
    mixed = index(0.5, 1.0, -1.0)
    strong = index(0.93, 0.93)
    index(0.0, -1.0)
    engine = PostgresDocumentSearchEngine(sessions)

    def ids(
        k: int | None, threshold: float, limit: int = 30, pooling: Pooling = 2
    ) -> list[UUID]:
        matches = engine.search_semantic(
            [1.0] + [0.0] * 383,
            candidate_chunks=k,
            pooling=pooling,
            threshold=threshold,
            limit=limit,
        )
        for match in matches:
            if match.id == mixed:
                assert match.snippet == "similarity 1.0"
        return [m.id for m in matches]

    assert ids(None, 0.91, pooling="max") == [mixed, strong]
    assert ids(1, 0.91, pooling="max") == [mixed]
    assert ids(None, 0.89) == [strong, mixed]
    assert ids(None, 0.91) == [strong]
    assert ids(None, 0.89, limit=1) == [strong]
    assert ids(1, 0.89) == [mixed]
    assert ids(1, 0.91) == []
    assert ids(2, 0.89) == [strong, mixed]


def test_lexical_search_ranks_distinct_documents_before_limit(
    api: TestClient, owner: str, sessions: sessionmaker[Session]
) -> None:
    def index(*passages: str) -> UUID:
        chunks = [IndexedChunk(p, [1.0] * 384) for p in passages]
        with patch.object(app.state.encoder, "encode", return_value=chunks):
            return UUID(upload(api, owner, " ".join(passages)))

    weak = index("trust")
    strong = index("trust trust", "trust trust trust", "trust trust")
    index("unrelated")
    engine = PostgresDocumentSearchEngine(sessions)
    hits = engine.search_lexical("trust", limit=2)
    assert [hit.id for hit in hits] == [strong, weak]
    assert hits[0].snippet == "trust trust trust"
