from unittest.mock import create_autospec

from wealth_api.application.clients import create_client
from wealth_api.application.ports import ClientRepository


def test_create_client_saves_the_assigned_identity() -> None:
    repository = create_autospec(ClientRepository, instance=True)
    client = create_client(
        repository, first_name="Jane", last_name="Doe", email="jane@example.com"
    )

    repository.add.assert_called_once_with(client)
    assert client.email == "jane@example.com"
    assert client.social_links == ()
