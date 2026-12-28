from fastapi.testclient import TestClient


def test_demo_is_linked_from_swagger_and_serves_assets(api: TestClient) -> None:
    schema = api.get("/openapi.json").json()
    assert "/demo" not in schema["paths"]
    assert "(/demo)" in schema["info"]["description"]
    summary = schema["paths"]["/documents/{document_id}/summary"]["post"]
    assert "(/demo)" in summary["description"]
    response = api.get("/demo")
    assert response.status_code == 200
    assert "Generate summary" in response.text
    for name in ("viewer.js", "viewer.css", "stream.mjs"):
        asset = api.get(f"/demo/assets/{name}")
        assert asset.status_code == 200
        assert ("css" if name.endswith("css") else "javascript") in asset.headers[
            "content-type"
        ]


def test_document_selector_only_lists_titles_and_ids(api: TestClient) -> None:
    assert api.get("/documents").json() == []
    client = api.post(
        "/clients",
        json={"first_name": "Jane", "last_name": "Doe", "email": "jane@example.com"},
    ).json()
    url = f"/clients/{client['id']}/documents"
    titles = ["Beta", "alpha", "alpha"]
    rows = []
    for title in titles:
        response = api.post(url, json={"title": title, "content": "Sample report"})
        assert response.status_code == 201
        rows.append({"id": response.json()["id"], "title": title})
    expected = sorted(rows, key=lambda row: (row["title"].lower(), row["id"]))
    assert api.get("/documents").json() == expected
    assert api.get("/documents?offset=1&limit=1").json() == expected[1:2]
    assert api.get("/documents?offset=3").json() == []
    for query in ("offset=-1", "limit=0", "limit=101"):
        assert api.get("/documents?" + query).status_code == 422
