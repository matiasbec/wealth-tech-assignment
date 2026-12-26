from wealth_api.application.clients import create_client
from wealth_api.domain.models import Client


def test_create_client_saves_the_assigned_identity() -> None:
    class Repository:
        def add(self, client: Client) -> None:
            self.saved = client

    repository = Repository()
    client = create_client(
        repository, first_name="Jane", last_name="Doe", email="jane@example.com"
    )

    assert client == repository.saved
    assert client.email == "jane@example.com"
    assert client.social_links == ()
