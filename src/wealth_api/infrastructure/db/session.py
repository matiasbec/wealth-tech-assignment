import os
from functools import cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker


@cache
def session_factory() -> sessionmaker[Session]:
    engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
    return sessionmaker(engine)
