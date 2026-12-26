from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from wealth_api.main import app


def test_health_without_database_or_credentials() -> None:
    with patch("wealth_api.main.BgeEncoder") as encoder, TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/health").status_code == 200
        encoder.assert_called_once()


def test_model_load_failure_prevents_startup() -> None:
    with patch(
        "wealth_api.main.BgeEncoder", side_effect=RuntimeError("model unavailable")
    ):
        with pytest.raises(RuntimeError, match="model unavailable"), TestClient(app):
            pass
