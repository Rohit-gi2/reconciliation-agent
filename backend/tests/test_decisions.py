from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import db
from app.main import app
from app.orm_models import AuditLog, Base, Invoice, Suggestion, Transaction


@pytest.mark.parametrize("payment, expected_status", [
    ("50.00", 409),
    ("99.99", 409),
    ("100.00", 200),
])
def test_approval_requires_payment_to_cover_invoice(
    monkeypatch: pytest.MonkeyPatch, payment: str, expected_status: int,
) -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    try:
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)
        monkeypatch.setattr(db, "_session_factory", lambda: factory)
        today = date(2026, 1, 15)
        with db.session_scope() as session:
            session.add_all([
                Invoice(id=1, invoice_no="INV-1001", customer="Acme", amount=Decimal("100.00"),
                        issue_date=today, due_date=today),
                Transaction(id=1, tx_date=today, payer="Acme", amount=Decimal(payment),
                            source_file="demo.csv", row_no=1, status="suggested"),
                Suggestion(id=1, transaction_id=1, invoice_id=1, method="fuzzy",
                           confidence=Decimal("0.90"), reason="Test suggestion"),
            ])

        route = "/api/suggestions/1/decision"
        with TestClient(app, base_url="http://localhost") as client:
            response = client.post(route, json={"decision": "approved"})
            assert response.status_code == expected_status
            with db.session_scope() as session:
                invoice_status = session.execute(select(Invoice.status)).scalar_one()
                transaction_status = session.execute(select(Transaction.status)).scalar_one()
                suggestion_status = session.execute(select(Suggestion.status)).scalar_one()
                audit_actions = list(session.scalars(select(AuditLog.action)))

            if expected_status == 409:
                assert "Flag it for review" in response.json()["detail"]
                assert (invoice_status, transaction_status, suggestion_status) == (
                    "open", "suggested", "pending",
                )
                assert audit_actions == []
                assert client.post(route, json={"decision": "flagged"}).status_code == 200
            else:
                assert (invoice_status, transaction_status, suggestion_status) == (
                    "paid", "matched", "approved",
                )
                assert audit_actions == ["approved"]
    finally:
        engine.dispose()
