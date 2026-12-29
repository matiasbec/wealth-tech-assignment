from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

from wealth_api.config import MAX_DOCUMENT_BYTES

# PostgreSQL text fields cannot store the NUL character.
TextValue = Annotated[str, StringConstraints(pattern=r"^[^\u0000]*$")]
NonBlankText = Annotated[
    TextValue, StringConstraints(strip_whitespace=True, min_length=1)
]


class ClientCreate(BaseModel):
    first_name: NonBlankText
    last_name: NonBlankText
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
        description=f"Plain text, up to {MAX_DOCUMENT_BYTES:,} UTF-8 bytes after JSON decoding."
    )


class DocumentResponse(DocumentCreate):
    content: TextValue = Field(description="Original document text.")
    id: UUID
    client_id: UUID
    created_at: datetime


class SearchQuery(BaseModel):
    q: NonBlankText = Field(
        description=(
            "Match client names, full name, email or description, ignoring case. "
            "Exact matches rank above prefixes, then other substrings. "
            "Document search (up to 256 tokens) combines English full-text "
            "and semantic rankings using reciprocal rank fusion. Semantic search "
            "scores each document by its best passage (minimum cosine similarity 0.55)."
        )
    )
    type: Literal["all", "client", "document"] = Field(
        default="all",
        description=(
            "Search clients, documents or both. By default clients appear first, "
            "followed by independently ranked documents."
        ),
    )
    client_id: UUID | None = Field(
        default=None,
        description="Restrict results to one client's documents. Requires type=document.",
    )
    expand: bool = Field(
        default=False,
        description=(
            "Expand q with the configured LLM into up to three alternative document "
            "queries. Client-only searches always stay local."
        ),
    )

    @model_validator(mode="after")
    def validate_client_filter(self) -> Self:
        if self.client_id is not None and self.type != "document":
            raise ValueError("client_id requires type=document")
        return self


class ClientHit(ClientResponse):
    type: Literal["client"]


class DocumentHit(BaseModel):
    type: Literal["document"]
    id: UUID
    client_id: UUID
    title: str
    snippet: str
    url: str


SearchHit = Annotated[ClientHit | DocumentHit, Field(discriminator="type")]
