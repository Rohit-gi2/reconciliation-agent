from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from app import llm
from app.main import MAX_CSV_BYTES, app
from app.models import InvoiceRow, TransactionRow


def test_model_only_receives_derived_evidence(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_LLM", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    tx: TransactionRow = {
        "id": 123456, "tx_date": date(2026, 1, 15), "payer": "Private Customer",
        "amount": Decimal("250.00"), "reference": "PRIVATE-INVOICE",
    }
    invoice: InvoiceRow = {
        "id": 789012, "invoice_no": "PRIVATE-INVOICE", "customer": "Private Customer",
        "amount": Decimal("500.00"), "due_date": date(2026, 1, 16),
    }
    call = SimpleNamespace(
        id="test-call", type="function", function=SimpleNamespace(name="list_candidates")
    )
    tool_request = Mock(tool_calls=[call])
    tool_request.model_dump.return_value = {"role": "assistant"}
    answer = SimpleNamespace(content=(
        '{"candidate": 1, "confidence": 0.8, "explanation": "Verify the outstanding balance."}'
    ))
    client = Mock()
    create = Mock(side_effect=[
        SimpleNamespace(choices=[SimpleNamespace(message=tool_request)]),
        SimpleNamespace(choices=[SimpleNamespace(message=answer)]),
    ])
    client.chat.completions.create = create
    client_factory = Mock(return_value=nullcontext(client))
    monkeypatch.setattr(llm, "OpenAI", client_factory)

    assert llm.suggest_with_llm(tx, [invoice]) == (
        invoice, 0.8, "Verify the outstanding balance. Policy: Partial payment.",
    )
    client_factory.assert_called_once_with(
        api_key="test-api-key",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        timeout=20.0,
    )
    payload = str(create.call_args_list)
    assert "payment_to_invoice_ratio" in payload
    assert "verify the outstanding balance" in payload
    assert "Possible bank fee" not in payload
    for private_value in ("Private Customer", "PRIVATE-INVOICE", "789012", "123456",
                          "test-api-key", "250.00", "500.00", "2026-01"):
        assert private_value not in payload


def test_api_blocks_cross_site_uploads() -> None:
    with TestClient(app, base_url="http://localhost:8080") as client:
        response = client.post("/api/webhook/bank-file", headers={"Origin": "https://example.org"})
        assert response.status_code == 403


def test_upload_rejects_oversized_csv() -> None:
    with TestClient(app, base_url="http://localhost:8080") as client:
        response = client.post("/api/webhook/bank-file", files={
            "file": ("bank.csv", b" " * (MAX_CSV_BYTES + 1), "text/csv"),
        })
        assert response.status_code == 413
