from datetime import date
from decimal import Decimal

from app.matching import exact_match, fuzzy_match
from app.models import InvoiceRow, TransactionRow


def invoice(
    *,
    id: int = 1,
    invoice_no: str = "INV-1001",
    customer: str = "Acme Manufacturing, LLC",
    amount: Decimal = Decimal("1200.00"),
    due_date: date = date(2026, 10, 15),
) -> InvoiceRow:
    return {
        "id": id,
        "invoice_no": invoice_no,
        "customer": customer,
        "amount": amount,
        "due_date": due_date,
    }


def transaction(
    *,
    id: int = 10,
    reference: str | None = "INV-1001",
    payer: str = "Acme Manufacturing LLC",
    amount: Decimal = Decimal("1200.00"),
    tx_date: date = date(2026, 10, 18),
) -> TransactionRow:
    return {
        "id": id,
        "reference": reference,
        "payer": payer,
        "amount": amount,
        "tx_date": tx_date,
    }


def test_exact_match_ignores_case_and_whitespace() -> None:
    result = exact_match(transaction(reference="  inv-1001 "), [invoice()])

    assert result is not None
    assert result[0]["id"] == 1
    assert result[1:] == (1.0, "exact", "Reference and amount match exactly.")


def test_exact_match_rejects_wrong_amount() -> None:
    assert exact_match(transaction(amount=Decimal("1199.99")), [invoice()]) is None


def test_fuzzy_match_accepts_name_variation_and_bank_fee() -> None:
    result = fuzzy_match(
        transaction(reference="", payer="ACME MANUFACTURING", amount=Decimal("1185.00")),
        [invoice()],
    )

    assert result is not None
    assert result[0]["invoice_no"] == "INV-1001"
    assert result[2] == "fuzzy"


def test_fuzzy_match_rejects_amount_outside_tolerance() -> None:
    result = fuzzy_match(transaction(amount=Decimal("1179.99")), [invoice()])

    assert result is None


def test_fuzzy_match_chooses_highest_scoring_candidate() -> None:
    candidates = [
        invoice(id=1, customer="Acme Holdings LLC"),
        invoice(id=2, invoice_no="INV-1002", customer="Acme Manufacturing LLC"),
    ]

    result = fuzzy_match(transaction(reference=""), candidates)

    assert result is not None
    assert result[0]["id"] == 2
