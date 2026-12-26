from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class Client:
    id: UUID
    first_name: str
    last_name: str
    email: str
    description: str | None
    social_links: tuple[str, ...]


@dataclass(frozen=True)
class Document:
    id: UUID
    client_id: UUID
    title: str
    content: str
    created_at: datetime
