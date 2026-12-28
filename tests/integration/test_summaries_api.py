import json
from collections.abc import AsyncGenerator
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from wealth_api.main import app

CONTENT = "Payment to José.\r\nAmount due: GBP 120."


@pytest.fixture
def content() -> str:
    return CONTENT


@pytest.fixture
def path(api: TestClient, content: str) -> str:
    client = api.post(
        "/clients",
        json={"first_name": "Jane", "last_name": "Doe", "email": "jane@example.com"},
    ).json()
    url = f"/clients/{client['id']}/documents"
    api.post(url, json={"title": "Other", "content": "Private correspondence."})
    doc = api.post(url, json={"title": "Private title", "content": content})
    assert doc.status_code == 201
    return f"/documents/{doc.json()['id']}/summary"


def events(body: str) -> list[tuple[str, dict[str, str]]]:
    result = []
    for frame in body.strip().split("\n\n"):
        if frame.startswith(":"):
            continue
        name, data = frame.splitlines()
        result.append(
            (name.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        )
    return result


@pytest.mark.parametrize(
    "content,suffix,words,expected",
    [
        (CONTENT, "", 2, False),
        (CONTENT, "?detailed=true", 2, False),
        ("payment " * 151, "", 30, False),
        ("payment " * 151, "?detailed=false", 30, False),
        ("payment " * 151, "?detailed=true", 60, True),
    ],
)
def test_summary_sends_only_selected_content_and_streams_json(
    api: TestClient, path: str, content: str, suffix: str, words: int, expected: bool
) -> None:
    async def stream(
        content: str, *, max_words: int, detailed: bool
    ) -> AsyncGenerator[str, None]:
        yield "José"
        yield "\n\nevent: done\nGBP 120."

    summarizer = Mock()
    summarizer.stream.side_effect = stream
    with patch.object(app.state, "summarizer", summarizer):
        assert api.get(path.removesuffix("/summary")).json()["content"] == content
        summarizer.stream.assert_not_called()
        response = api.post(path + suffix)
    summarizer.stream.assert_called_once_with(
        content, max_words=words, detailed=expected
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert events(response.text) == [
        ("delta", {"text": "José"}),
        ("delta", {"text": "\n\nevent: done\nGBP 120."}),
        ("done", {}),
    ]


def test_missing_credentials_return_json_before_streaming(
    api: TestClient, path: str
) -> None:
    with patch.object(app.state, "summarizer", None):
        response = api.post(path)
    assert response.status_code == 503
    assert response.json() == {"detail": "Document summaries are not configured"}


def test_unknown_document_skips_provider(api: TestClient) -> None:
    with patch.object(app.state, "summarizer") as summarizer:
        response = api.post(f"/documents/{uuid4()}/summary")
        assert response.status_code == 404
        assert response.json() == {"detail": "Document not found"}
        assert api.post("/documents/not-a-uuid/summary").status_code == 422
        summarizer.stream.assert_not_called()


@pytest.mark.parametrize("mode", ["timeout", "partial", "empty"])
def test_failed_stream_never_signals_success(
    api: TestClient, path: str, mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    async def stream(
        content: str, *, max_words: int, detailed: bool
    ) -> AsyncGenerator[str, None]:
        if mode == "empty":
            return
        if mode == "partial":
            yield "So far"
        raise TimeoutError("private provider error")

    summarizer = Mock()
    summarizer.stream.side_effect = stream
    with patch.object(app.state, "summarizer", summarizer):
        response = api.post(path)
    assert response.status_code == 200
    frames = events(response.text)
    assert [name for name, _ in frames] == (
        ["delta", "error"] if mode == "partial" else ["error"]
    )
    assert frames[-1][1] == {"detail": "Could not generate summary"}
    assert "private provider error" not in caplog.text
    assert CONTENT not in caplog.text
    assert api.get(path.removesuffix("/summary")).status_code == 200


def test_invalid_detail_flag_skips_provider(api: TestClient, path: str) -> None:
    with patch.object(app.state, "summarizer") as summarizer:
        assert api.post(path + "?detailed=invalid").status_code == 422
        summarizer.stream.assert_not_called()


def test_summary_openapi(api: TestClient) -> None:
    operation = api.get("/openapi.json").json()["paths"][
        "/documents/{document_id}/summary"
    ]["post"]
    flag = next(p for p in operation["parameters"] if p["name"] == "detailed")
    assert flag["in"] == "query" and not flag["required"]
    assert flag["schema"]["default"] is False
    responses = operation["responses"]
    assert "text/event-stream" in responses["200"]["content"]
    assert {"404", "422", "503"} <= responses.keys()
