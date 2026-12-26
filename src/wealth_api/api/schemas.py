from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints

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


def non_blank_title(value: str) -> str:
    if not value.strip():
        raise ValueError("Title cannot be blank")
    return value


class DocumentCreate(BaseModel):
    title: Annotated[
        TextValue,
        Field(description="Non-blank document title."),
        AfterValidator(non_blank_title),
    ]
    content: TextValue = Field(
        description="Plain text, up to 1,000,000 UTF-8 bytes after JSON decoding."
    )


class DocumentResponse(DocumentCreate):
    id: UUID
    client_id: UUID
    created_at: datetime
