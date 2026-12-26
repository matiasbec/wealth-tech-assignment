import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from wealth_api.application.exceptions import (
    ClientNotFound,
    DocumentTooLarge,
    EmbeddingFailed,
    EmptyDocument,
)
from wealth_api.application.ports import DocumentEncoder, DocumentRepository
from wealth_api.domain.models import Document

MAX_CONTENT_BYTES = 1_000_000
CHUNK_TOKENS = 256
OVERLAP_TOKENS = 32
logger = logging.getLogger(__name__)


def create_document(
    repository: DocumentRepository,
    encoder: DocumentEncoder,
    *,
    client_id: UUID,
    title: str,
    content: str,
) -> Document:
    if len(content.encode("utf-8")) > MAX_CONTENT_BYTES:
        raise DocumentTooLarge
    if not content.strip():
        raise EmptyDocument
    if not repository.client_exists(client_id):
        raise ClientNotFound

    try:
        chunks = encoder.encode(content)
    except Exception as exc:
        logger.error("Document encoding failed (%s)", type(exc).__name__)
        raise EmbeddingFailed from exc
    if not chunks:
        raise EmptyDocument

    document = Document(uuid4(), client_id, title, content, datetime.now(UTC))
    repository.add(document, chunks)
    return document
