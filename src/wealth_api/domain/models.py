from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class Client:
    id: UUID
    first_name: str
    last_name: str
    email: str
    description: str | None
    social_links: tuple[str, ...]
