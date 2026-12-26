from uuid import uuid4

from wealth_api.application.ports import ClientRepository
from wealth_api.domain.models import Client


def create_client(
    repository: ClientRepository,
    *,
    first_name: str,
    last_name: str,
    email: str,
    description: str | None = None,
    social_links: tuple[str, ...] = (),
) -> Client:
    client = Client(
        id=uuid4(),
        first_name=first_name,
        last_name=last_name,
        email=email,
        description=description,
        social_links=social_links,
    )
    repository.add(client)
    return client
