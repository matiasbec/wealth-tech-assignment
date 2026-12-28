from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from wealth_api.main import app


def create_profile(api: TestClient, **changes: str) -> dict[str, object]:
    data = {
        "first_name": "John",
        "last_name": "Doe",
        "email": "john.doe@neviswealth.com",
        **changes,
    }
    response = api.post("/clients", json=data)
    assert response.status_code == 201
    return dict(response.json())


@pytest.mark.parametrize("q", ["NevisWealth", "  john DOE  ", "doE", "planNING"])
def test_match_profile_fields_without_inference(api: TestClient, q: str) -> None:
    client = create_profile(api, description="Retirement planning")
    create_profile(api, first_name="Sam", last_name="Lee", email="sam@example.org")
    with patch.object(app.state.encoder, "encode_query") as encode:
        response = api.get("/search", params={"q": q, "type": "client"})
        encode.assert_not_called()
    assert response.status_code == 200
    assert response.json() == [{"type": "client", **client}]


def test_default_scope_and_multiple_matches_on_one_client(api: TestClient) -> None:
    client = create_profile(api, description="John Doe")
    default = api.get("/search", params={"q": "john"})
    explicit = api.get("/search", params={"q": "john", "type": "all"})
    assert default.status_code == explicit.status_code == 200
    assert default.json() == explicit.json() == [{"type": "client", **client}]


def test_best_field_wins_then_stable_name_order(api: TestClient) -> None:
    middle = create_profile(api, first_name="Adam", description="Lives in Oxford")
    prefix = create_profile(api, first_name="Zoe", description="Oxford resident")
    exact = create_profile(api, first_name="Sam", last_name="Oxford")
    other_prefix = create_profile(api, first_name="Amy", description="Oxford graduate")
    response = api.get("/search", params={"q": "oxford"})
    assert response.status_code == 200
    expected = [exact, other_prefix, prefix, middle]
    assert [r["id"] for r in response.json()] == [c["id"] for c in expected]


@pytest.mark.parametrize("q", ["%", "_", "\\"])
def test_search_is_literal(api: TestClient, q: str) -> None:
    match = create_profile(api, description=f"code{q}1")
    create_profile(api, first_name="Alex", description="codeX1")
    response = api.get("/search", params={"q": q})
    assert response.status_code == 200
    assert response.json() == [{"type": "client", **match}]


def test_limit_and_ties(api: TestClient) -> None:
    profiles = [create_profile(api, email=f"profile{i}@example.org") for i in range(12)]
    expected = sorted(str(c["id"]) for c in profiles)[:10]
    for _ in range(2):
        result = api.get("/search", params={"q": "Doe"})
        assert [hit["id"] for hit in result.json()] == expected


def test_no_match(api: TestClient) -> None:
    create_profile(api)
    result = api.get("/search", params={"q": "no such person"})
    assert result.status_code == 200
    assert result.json() == []


@pytest.mark.parametrize(
    "params",
    [{}, {"q": ""}, {"q": "  \t"}, {"q": "x\x00y"}, {"q": "John", "type": "other"}],
)
def test_invalid_query(api: TestClient, params: dict[str, str]) -> None:
    assert api.get("/search", params=params).status_code == 422


def test_search_openapi(api: TestClient) -> None:
    openapi = api.get("/openapi.json").json()
    for hit in ("ClientHit", "DocumentHit"):
        assert "type" in openapi["components"]["schemas"][hit]["required"]
    spec = openapi["paths"]["/search"]["get"]
    fields = {field["name"]: field for field in spec["parameters"]}
    assert "501" not in spec["responses"]
    assert "reciprocal rank fusion" in fields["q"]["description"]
    assert fields["q"]["required"]
    assert "prefix" in fields["q"]["description"]
    assert fields["type"]["schema"]["enum"] == ["all", "client", "document"]
    assert fields["type"]["schema"]["default"] == "all"
    assert "client" in fields["type"]["description"]
    assert fields["expand"]["schema"]["default"] is False
    assert "Search-Expansion" in spec["responses"]["200"]["headers"]
    assert not fields["client_id"]["required"]
    assert "type=document" in fields["client_id"]["description"]
    assert any(
        t.get("format") == "uuid" for t in fields["client_id"]["schema"]["anyOf"]
    )
    header = spec["responses"]["200"]["headers"]["Search-Degraded"]
    assert header["schema"]["enum"] == ["semantic"]
    assert not header.get("required", False)
    schema = spec["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["type"] == "array"
    assert schema["items"]["discriminator"]["propertyName"] == "type"
