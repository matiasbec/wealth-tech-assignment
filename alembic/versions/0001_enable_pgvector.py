"""Enable vector storage and similarity operators."""

from alembic import op

revision = "0001_enable_pgvector"
down_revision = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    # The extension can predate this app and be shared by other schemas.
    pass
