import os
from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from .orm_models import AuditLog


@lru_cache(maxsize=1)
def _session_factory() -> sessionmaker[Session]:
    url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql+psycopg")
    engine: Engine = create_engine(url)
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Commit on success; roll back on error, then close the session."""
    with _session_factory()() as session:
        with session.begin():
            yield session


def audit(
    session: Session,
    actor: str,
    action: str,
    entity: str,
    entity_id: int,
    detail: str = "",
) -> None:
    session.add(
        AuditLog(
            actor=actor,
            action=action,
            entity=entity,
            entity_id=entity_id,
            detail=detail,
        )
    )
