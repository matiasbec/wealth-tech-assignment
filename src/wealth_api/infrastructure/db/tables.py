from uuid import UUID

from sqlalchemy import ARRAY, Index, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

CLIENT_IDENTITY_INDEX = "uq_clients_identity"


class Base(DeclarativeBase):
    pass


class ClientRow(Base):
    __tablename__ = "clients"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    first_name: Mapped[str] = mapped_column(Text)
    last_name: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    social_links: Mapped[list[str]] = mapped_column(ARRAY(Text))

    __table_args__ = (
        Index(
            CLIENT_IDENTITY_INDEX,
            func.lower(func.btrim(first_name)),
            func.lower(func.btrim(last_name)),
            func.lower(func.btrim(email)),
            unique=True,
        ),
    )
