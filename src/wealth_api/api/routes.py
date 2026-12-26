from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from wealth_api.api.dependencies import client_repository
from wealth_api.api.schemas import ClientCreate, ClientResponse
from wealth_api.application.clients import create_client
from wealth_api.application.ports import ClientAlreadyExists, ClientRepository
from wealth_api.domain.models import Client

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
