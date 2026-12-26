from datetime import UTC, datetime
from uuid import uuid4

import pytest

from wealth_api.domain.models import Client, Document
from wealth_api.infrastructure.db.tables import ClientRow, DocumentRow


@pytest.mark.parametrize(
    ("description", "links"),
    [(None, ()), ("Annual review", ("https://example.com/a", "https://example.com/b"))],
)
def test_client_round_trip_preserves_optional_fields_and_link_types(
    description: str | None, links: tuple[str, ...]
) -> None:
    client = Client(
        id=uuid4(),
        first_name="Jane",
        last_name="Doe",
        email="jane@example.com",
        description=description,
        social_links=links,
    )

    row = ClientRow.from_domain(client)
    assert row.social_links == list(links)
    restored = row.to_domain()
    row.social_links.append("https://example.com/c")
    assert restored == client
    assert restored.social_links == links


def test_document_round_trip_preserves_identity_text_and_timestamp() -> None:
    document = Document(
        id=uuid4(),
        client_id=uuid4(),
        title="Statement",
        content="  May\r\nBalance: \u00a3123.45\n",
        created_at=datetime(2026, 5, 1, 9, 30, tzinfo=UTC),
    )

    row = DocumentRow.from_domain(document)
    assert row.id == document.id
    assert row.client_id == document.client_id
    assert row.content == document.content
    assert row.to_domain() == document
