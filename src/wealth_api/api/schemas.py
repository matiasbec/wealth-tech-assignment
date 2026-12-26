from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, EmailStr, StringConstraints

# PostgreSQL text fields cannot store the NUL character.
TextValue = Annotated[str, StringConstraints(pattern=r"^[^\u0000]*$")]
Name = Annotated[TextValue, StringConstraints(strip_whitespace=True, min_length=1)]


class ClientCreate(BaseModel):
    first_name: Name
    last_name: Name
    email: EmailStr
    description: TextValue | None = None
    social_links: tuple[TextValue, ...] = ()


class ClientResponse(ClientCreate):
    id: UUID
