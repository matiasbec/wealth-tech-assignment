from typing import Protocol

from wealth_api.domain.models import Client


class ClientAlreadyExists(Exception):
    """A client with the same normalized name and email already exists."""


class ClientRepository(Protocol):
    def add(self, client: Client) -> None: ...
