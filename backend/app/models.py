"""Shared typed shapes at database, matching, and evaluation boundaries."""
from datetime import date
from decimal import Decimal
from typing import Literal, TypedDict


MatchMethod = Literal["exact", "fuzzy", "llm", "duplicate"]


class InvoiceRow(TypedDict):
    id: int
    invoice_no: str
    customer: str
    amount: Decimal
    due_date: date


class TransactionRow(TypedDict):
    id: int
    tx_date: date
    payer: str
    amount: Decimal
    reference: str | None


class PredictionRow(TypedDict):
    method: str | None
    invoice_no: str | None


class EvaluationRow(PredictionRow):
    row_no: int
    status: str | None


class IdRow(TypedDict):
    id: int


class InvoiceIdRow(TypedDict):
    invoice_id: int


class RejectedRow(TypedDict):
    transaction_id: int
    invoice_id: int


class StatusCountRow(TypedDict):
    status: str
    n: int
