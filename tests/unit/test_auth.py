from collections.abc import Iterator
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from wealth_api.main import create_app


@pytest.fixture
def hosted(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("BASIC_AUTH_USERNAME", "reviewer")
    monkeypatch.setenv("BASIC_AUTH_PASSWORD", "test:only")
    with patch("wealth_api.main.BgeEncoder"), TestClient(create_app()) as client:
        yield client


@pytest.mark.parametrize(
    "username,password",
    [(None, None), (None, "pw"), ("reviewer", None), ("a:b", "pw"), ("user", " ")],
)
def test_default_environment_requires_credentials(
    monkeypatch: pytest.MonkeyPatch, username: str | None, password: str | None
) -> None:
    monkeypatch.delenv("APP_ENV")
    monkeypatch.delenv("BASIC_AUTH_USERNAME", raising=False)
    monkeypatch.delenv("BASIC_AUTH_PASSWORD", raising=False)
    if username is not None:
        monkeypatch.setenv("BASIC_AUTH_USERNAME", username)
    if password is not None:
        monkeypatch.setenv("BASIC_AUTH_PASSWORD", password)
    with pytest.raises(RuntimeError, match="BASIC_AUTH"):
        create_app()


@pytest.mark.parametrize(
    "path",
    ["/health", "/docs", "/redoc", "/openapi.json", "/demo", "/demo/assets/viewer.js"],
)
def test_browser_challenge_and_authenticated_access(
    hosted: TestClient, path: str
) -> None:
    denied = hosted.get(path)
    assert denied.status_code == 401
    assert denied.headers["www-authenticate"].startswith('Basic realm="Wealth Search"')
    assert hosted.get(path, auth=("reviewer", "test:only")).status_code == 200


def test_authentication_precedes_validation_and_database_access(
    hosted: TestClient,
) -> None:
    assert hosted.post("/clients").status_code == 401
    assert hosted.get("/documents").status_code == 401
    assert hosted.get("/search?q=sample").status_code == 401
    assert hosted.post("/documents/invalid/summary").status_code == 401
    assert hosted.get("/health", auth=("other", "test:only")).status_code == 401
    assert hosted.get("/health", auth=("reviewer", "wrong")).status_code == 401
    for value in ("Bearer token", "Basic !!!"):
        assert (
            hosted.get("/health", headers={"Authorization": value}).status_code == 401
        )


def test_unknown_environment_blocks_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "prodution")
    with pytest.raises(RuntimeError, match="APP_ENV"):
        create_app()


def test_local_environment_allows_access_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    with patch("wealth_api.main.BgeEncoder"), TestClient(create_app()) as client:
        assert client.get("/docs").status_code == 200
