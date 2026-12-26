"""Prevent duplicate client profiles while allowing shared email addresses."""

import sqlalchemy as sa
from alembic import op

revision = "0003_client_identity"
down_revision = "0002_create_clients"


def upgrade() -> None:
    op.create_index(
        "uq_clients_identity",
        "clients",
        [
            sa.text("lower(btrim(first_name))"),
            sa.text("lower(btrim(last_name))"),
            sa.text("lower(btrim(email))"),
        ],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_clients_identity", table_name="clients")
