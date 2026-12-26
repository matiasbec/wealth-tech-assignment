from fastapi.testclient import TestClient

from wealth_api.main import app


def test_health_without_database_or_credentials() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
