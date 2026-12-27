from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from wealth_api.api.dependencies import (
    client_repository,
    document_encoder,
    document_repository,
)
from wealth_api.api.schemas import (
    ClientCreate,
    ClientHit,
    ClientResponse,
    DocumentCreate,
    DocumentResponse,
    SearchHit,
    SearchQuery,
)
from wealth_api.application.clients import create_client
from wealth_api.application.documents import create_document
from wealth_api.application.exceptions import (
    ClientAlreadyExists,
    ClientNotFound,
    DocumentTooLarge,
    EmbeddingFailed,
    EmptyDocument,
)
from wealth_api.application.ports import (
    ClientRepository,
    DocumentEncoder,
    DocumentRepository,
)
from wealth_api.domain.models import Client, Document

router = APIRouter()


@router.post(
    "/clients",
    status_code=status.HTTP_201_CREATED,
    response_model=ClientResponse,
    responses={
        409: {"description": "A client with this name and email already exists."}
    },
)
def register_client(
    body: ClientCreate,
    repository: Annotated[ClientRepository, Depends(client_repository)],
) -> Client:
    """Clients may share an email. The combination of first name, last name
    and email must be unique, ignoring case and surrounding spaces.
    """
    try:
        return create_client(
            repository,
            first_name=body.first_name,
            last_name=body.last_name,
            email=body.email,
            description=body.description,
            social_links=body.social_links,
        )
    except ClientAlreadyExists as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Client already exists"
        ) from exc


@router.post(
    "/clients/{client_id}/documents",
    status_code=201,
    response_model=DocumentResponse,
    responses={
        404: {"description": "Client not found."},
        413: {"description": "Document content exceeds 1,000,000 UTF-8 bytes."},
        500: {"description": "The document could not be indexed."},
    },
)
def register_document(
    client_id: UUID,
    body: DocumentCreate,
    repository: Annotated[DocumentRepository, Depends(document_repository)],
    encoder: Annotated[DocumentEncoder, Depends(document_encoder)],
) -> Document:
    """Store text and index its passages synchronously. Repeated uploads create separate documents."""
    try:
        return create_document(
            repository,
            encoder,
            client_id=client_id,
            title=body.title,
            content=body.content,
        )
    except ClientNotFound as exc:
        raise HTTPException(404, "Client not found") from exc
    except DocumentTooLarge as exc:
        raise HTTPException(413, "Content exceeds 1,000,000 UTF-8 bytes") from exc
    except EmptyDocument as exc:
        raise HTTPException(422, "Content must contain searchable text") from exc
    except EmbeddingFailed as exc:
        raise HTTPException(500, detail="The document could not be indexed.") from exc


@router.get(
    "/documents/{document_id}",
    response_model=DocumentResponse,
    responses={404: {"description": "Document not found."}},
)
def get_document(
    document_id: UUID,
    repository: Annotated[DocumentRepository, Depends(document_repository)],
) -> Document:
    """Return the original title and complete text, preserving line breaks."""
    document = repository.get(document_id)
    if document is None:
        raise HTTPException(404, "Document not found")
    return document


@router.get(
    "/search", responses={501: {"description": "Document search is not available yet."}}
)
def search(
    params: Annotated[SearchQuery, Query()],
    repository: Annotated[ClientRepository, Depends(client_repository)],
) -> list[SearchHit]:
    """Return up to 10 clients. Break ties by last name, first name and ID."""
    if params.type == "document":
        raise HTTPException(501, "Document search is not available yet")
    clients = repository.search(params.q, limit=10)
    return [ClientHit(type="client", **asdict(client)) for client in clients]
