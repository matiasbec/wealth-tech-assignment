"""Store client profiles."""

import sqlalchemy as sa
from alembic import op

revision = "0002_create_clients"
down_revision = "0001_enable_pgvector"


def upgrade() -> None:
    op.create_table(
        "clients",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("first_name", sa.Text(), nullable=False),
        sa.Column("last_name", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("social_links", sa.ARRAY(sa.Text()), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("clients")
