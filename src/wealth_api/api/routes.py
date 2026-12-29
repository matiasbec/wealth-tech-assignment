import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.sse import EventSourceResponse, ServerSentEvent

from wealth_api.api.dependencies import (
    client_repository,
    document_encoder,
    document_repository,
    document_search_engine,
    document_summarizer,
    query_expander,
    required_document,
)
from wealth_api.api.schemas import (
    ClientCreate,
    ClientHit,
    ClientResponse,
    DocumentCreate,
    DocumentHit,
    DocumentResponse,
    SearchHit,
    SearchQuery,
)
from wealth_api.application.clients import create_client
from wealth_api.application.documents import CHUNK_TOKENS, create_document
from wealth_api.application.exceptions import (
    ClientAlreadyExists,
    ClientNotFound,
    DocumentTooLarge,
    EmbeddingFailed,
    EmptyDocument,
    InvalidSearchQuery,
)
from wealth_api.application.ports import (
    ClientRepository,
    DocumentEncoder,
    DocumentRepository,
    DocumentSearchEngine,
    DocumentSummarizer,
    DocumentTitle,
    QueryExpander,
)
from wealth_api.application.search import RESULT_LIMIT, search_documents
from wealth_api.application.summaries import stream_summary
from wealth_api.config import MAX_DOCUMENT_BYTES
from wealth_api.domain.models import Client, Document

logger = logging.getLogger(__name__)
router = APIRouter()
DOCUMENT_TOO_LARGE = f"Content exceeds {MAX_DOCUMENT_BYTES:,} UTF-8 bytes"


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
        413: {"description": DOCUMENT_TOO_LARGE},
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
            max_content_bytes=MAX_DOCUMENT_BYTES,
        )
    except ClientNotFound as exc:
        raise HTTPException(404, "Client not found") from exc
    except DocumentTooLarge as exc:
        raise HTTPException(413, DOCUMENT_TOO_LARGE) from exc
    except EmptyDocument as exc:
        raise HTTPException(422, "Content must contain searchable text") from exc
    except EmbeddingFailed as exc:
        raise HTTPException(500, detail="The document could not be indexed.") from exc


@router.get("/documents")
def list_documents(
    repository: Annotated[DocumentRepository, Depends(document_repository)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> list[DocumentTitle]:
    """List document IDs and titles alphabetically, breaking ties by ID."""
    return repository.titles(offset=offset, limit=limit)


@router.get(
    "/documents/{document_id}",
    response_model=DocumentResponse,
    responses={404: {"description": "Document not found."}},
)
def get_document(
    document: Annotated[Document, Depends(required_document)],
) -> Document:
    """Return the original title and complete text, preserving line breaks."""
    return document


@router.post(
    "/documents/{document_id}/summary",
    response_class=EventSourceResponse,
    responses={
        200: {"description": "SSE text deltas followed by done or error."},
        404: {"description": "Document not found."},
        503: {"description": "Document summaries are not configured."},
    },
)
async def summarize_document(
    document: Annotated[Document, Depends(required_document)],
    summarizer: Annotated[DocumentSummarizer, Depends(document_summarizer)],
    detailed: Annotated[
        bool,
        Query(
            description=(
                "Ignored for documents of 150 words or fewer, which target 30% of the original length. "
                "For longer documents, request 40% (up to 400 words) instead of the default "
                "20% (up to 120 words)."
            )
        ),
    ] = False,
) -> AsyncIterator[ServerSentEvent]:
    """Send the full document text to the configured LLM and stream a new summary.

    [Open the summary viewer](/demo) to read the text as it arrives.

    Both modes ask for stated facts only, without calculations or inferences.
    Append the JSON text field of each delta event. Only a done event confirms
    completion. Discard partial output on error or disconnect. Summaries are not stored.
    """
    has_text = False
    try:
        async with aclosing(
            stream_summary(summarizer, document.content, detailed=detailed)
        ) as stream:
            async for delta in stream:
                if delta.strip():
                    has_text = True
                yield ServerSentEvent(event="delta", data={"text": delta})
        if not has_text:
            raise ValueError("Empty summary")
    except Exception as exc:
        logger.warning("Summary failed (%s)", type(exc).__name__)
        yield ServerSentEvent(
            event="error", data={"detail": "Could not generate summary"}
        )
        return
    yield ServerSentEvent(event="done", data={})


@router.get(
    "/search",
    responses={
        200: {
            "description": "Ranked matches, possibly empty.",
            "headers": {
                "Search-Expansion": {
                    "description": "Outcome when document query expansion was requested.",
                    "schema": {
                        "type": "string",
                        "enum": ["applied", "unchanged", "unavailable"],
                    },
                },
                "Search-Degraded": {
                    "description": "Present only when query encoding failed and documents were searched by keyword alone.",
                    "schema": {"type": "string", "enum": ["semantic"]},
                },
            },
        }
    },
)
def search(
    response: Response,
    params: Annotated[SearchQuery, Query()],
    repository: Annotated[ClientRepository, Depends(client_repository)],
    engine: Annotated[DocumentSearchEngine, Depends(document_search_engine)],
    expander: Annotated[QueryExpander | None, Depends(query_expander)],
    encoder: Annotated[DocumentEncoder, Depends(document_encoder)],
) -> list[SearchHit]:
    """Return up to 10 hits per type. Follow a document's URL to read its full text.

    With `type=document`, pass `client_id` to search only that client's documents.
    An unknown UUID returns an empty array. Other types reject the filter with 422.

    Set `expand=true` to send the search text to the configured LLM for
    document search. The client filter applies to each alternative.
    `Search-Expansion` reports `applied`, `unchanged` (no alternative)
    or `unavailable` (missing credentials or failure, original search only).
    Client-only searches skip expansion.

    If query encoding fails for `all` or `document`, the API returns **200 OK**
    with `Search-Degraded: semantic`. Only keywords contribute to document
    matches. Client search is unaffected. Even an empty array may miss
    semantically related documents in this mode.
    """
    hits: list[SearchHit] = []
    if params.type != "client":
        try:
            result = search_documents(
                engine,
                encoder,
                params.q,
                client_id=params.client_id,
                expand=params.expand,
                expander=expander,
            )
        except InvalidSearchQuery as exc:
            raise HTTPException(
                422, f"Document search requires 1 to {CHUNK_TOKENS} query tokens."
            ) from exc
        if result.expansion:
            response.headers["Search-Expansion"] = result.expansion
        if result.semantic_unavailable:
            response.headers["Search-Degraded"] = "semantic"
        hits.extend(
            DocumentHit(type="document", **asdict(doc), url=f"/documents/{doc.id}")
            for doc in result.matches
        )
    if params.type != "document":
        clients = repository.search(params.q, limit=RESULT_LIMIT)
        return [ClientHit(type="client", **asdict(c)) for c in clients] + hits
    return hits
