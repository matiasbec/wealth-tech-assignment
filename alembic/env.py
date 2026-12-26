import os

from alembic import context
from sqlalchemy import create_engine, pool

from wealth_api.infrastructure.db.tables import Base

database_url = os.environ["DATABASE_URL"]


def run_migrations() -> None:
    if context.is_offline_mode():
        context.configure(
            url=database_url, literal_binds=True, target_metadata=Base.metadata
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
