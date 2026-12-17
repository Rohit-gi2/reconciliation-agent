import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import db
from app.orm_models import AuditLog, Base


def test_session_scope_commits_on_success_and_rolls_back_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        Base.metadata.create_all(engine)
        monkeypatch.setattr(
            db,
            "_session_factory",
            lambda: sessionmaker(bind=engine, expire_on_commit=False),
        )
        with db.session_scope() as session:
            db.audit(session, "reviewer", "approved", "suggestion", 1, "approved")

        with pytest.raises(RuntimeError, match="abort transaction"):
            with db.session_scope() as session:
                db.audit(session, "reviewer", "rejected", "suggestion", 2, "rejected")
                raise RuntimeError("abort transaction")

        with db.session_scope() as session:
            rows = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()

        assert [(row.action, row.entity_id) for row in rows] == [("approved", 1)]
    finally:
        engine.dispose()

