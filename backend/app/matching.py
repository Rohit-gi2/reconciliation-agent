"""Ingest a bank file, then create match suggestions: exact -> fuzzy -> LLM. Nothing is auto-approved."""
import csv
import logging
from datetime import date
from decimal import Decimal
from pathlib import Path
from rapidfuzz import fuzz, utils
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .db import audit, session_scope
from .llm import suggest_with_llm
from .models import (
    InvoiceRow,
    MatchMethod,
    TransactionRow,
)
from .orm_models import Invoice, Suggestion, Transaction

log = logging.getLogger("matching")
TOLERANCE = Decimal("20.00")  # max amount difference for a fuzzy match (covers bank fees)
MIN_NAME_SIMILARITY = 0.80
MIN_SCORE = 0.70
MatchResult = tuple[InvoiceRow, float, MatchMethod, str]


def _required_csv_value(row: dict[str, str | None], key: str) -> str:
    value = row.get(key)
    if value is None:
        raise ValueError(f"Missing required CSV value: {key}")
    return value


def _transaction_row(transaction: Transaction) -> TransactionRow:
    return {
        "id": transaction.id,
        "tx_date": transaction.tx_date,
        "payer": transaction.payer,
        "amount": transaction.amount,
        "reference": transaction.reference,
    }


def _invoice_row(invoice: Invoice) -> InvoiceRow:
    return {
        "id": invoice.id,
        "invoice_no": invoice.invoice_no,
        "customer": invoice.customer,
        "amount": invoice.amount,
        "due_date": invoice.due_date,
    }


def ingest(path: str | Path) -> None:
    """Load transactions from CSV (tx_date,payer,amount,reference). Safe to run twice on the same file."""
    name = Path(path).name
    with open(path, newline="") as f, session_scope() as session:
        for n, row in enumerate(csv.DictReader(f), start=1):
            tx_date = _required_csv_value(row, "tx_date")
            payer = _required_csv_value(row, "payer")
            amount = _required_csv_value(row, "amount")
            reference = row.get("reference") or None
            session.execute(
                pg_insert(Transaction)
                .values(
                    tx_date=date.fromisoformat(tx_date),
                    payer=payer,
                    amount=Decimal(amount),
                    reference=reference,
                    source_file=name,
                    row_no=n,
                )
                .on_conflict_do_nothing(
                    index_elements=[Transaction.source_file, Transaction.row_no]
                )
            )


def exact_match(tx: TransactionRow, invoices: list[InvoiceRow]) -> MatchResult | None:
    ref = (tx["reference"] or "").strip().upper()
    for inv in invoices:
        invoice_no = (inv["invoice_no"] or "").strip().upper()
        if ref == invoice_no and tx["amount"] == inv["amount"]:
            return inv, 1.0, "exact", "Reference and amount match exactly."
    return None


def fuzzy_match(tx: TransactionRow, invoices: list[InvoiceRow]) -> MatchResult | None:
    best: MatchResult | None = None
    for inv in invoices:
        diff = abs(tx["amount"] - inv["amount"])
        if diff > TOLERANCE:
            continue
        name = fuzz.token_set_ratio(tx["payer"], inv["customer"], processor=utils.default_process) / 100
        if name < MIN_NAME_SIMILARITY:
            continue
        days = (tx["tx_date"] - inv["due_date"]).days
        date_ok = 1.0 if -7 <= days <= 30 else 0.0
        score = 0.7 * name + 0.2 * (1 - float(diff / TOLERANCE)) + 0.1 * date_ok
        if score >= MIN_SCORE and (best is None or score > best[1]):
            reason = (f"Payer name {name:.0%} similar, amount differs by {diff}, "
                      f"paid {days} days relative to due date.")
            best = (inv, round(score, 2), "fuzzy", reason)
    return best


def llm_match(
    tx: TransactionRow, candidates: list[InvoiceRow], reserved_invoice_ids: set[int]
) -> MatchResult | None:
    suggestion = suggest_with_llm(tx, candidates, reserved_invoice_ids)
    if suggestion is None:
        return None
    invoice, confidence, reason = suggestion
    return invoice, round(confidence, 2), "llm", reason


def run_matching() -> int:
    created = 0
    with session_scope() as session:
        transaction_entities = session.scalars(
            select(Transaction)
            .where(Transaction.status == "unmatched")
            .order_by(Transaction.id)
        ).all()
        transactions = [_transaction_row(transaction) for transaction in transaction_entities]
        transactions_by_id = {transaction.id: transaction for transaction in transaction_entities}
        invoice_entities = session.scalars(
            select(Invoice).where(Invoice.status == "open")
        ).all()
        invoices = [_invoice_row(invoice) for invoice in invoice_entities]
        taken = set(
            session.scalars(
                select(Suggestion.invoice_id).where(
                    Suggestion.status.in_(("pending", "approved"))
                )
            ).all()
        )
        rejected = {
            (transaction_id, invoice_id)
            for transaction_id, invoice_id in session.execute(
                select(Suggestion.transaction_id, Suggestion.invoice_id).where(
                    Suggestion.status == "rejected"
                )
            )
        }

        for tx in transactions:
            candidates = [i for i in invoices if (tx["id"], i["id"]) not in rejected]
            result = (exact_match(tx, candidates) or fuzzy_match(tx, candidates)
                      or llm_match(tx, candidates, taken))
            if result is None:
                transactions_by_id[tx["id"]].status = "unresolved"
                audit(session, "system", "unresolved", "transaction", tx["id"],
                      "No candidate invoice found")
                continue
            inv, conf, method, reason = result
            if inv["id"] in taken:
                method, conf = "duplicate", min(conf, 0.30)
                reason = f"Invoice {inv['invoice_no']} already has a match: possible duplicate payment. {reason}"
            suggestion_id = session.execute(
                pg_insert(Suggestion)
                .values(
                    transaction_id=tx["id"],
                    invoice_id=inv["id"],
                    method=method,
                    confidence=conf,
                    reason=reason,
                )
                .on_conflict_do_nothing()
                .returning(Suggestion.id)
            ).scalar_one_or_none()
            if suggestion_id is not None:
                transactions_by_id[tx["id"]].status = "suggested"
                audit(session, method, "suggested", "suggestion", suggestion_id,
                      f"tx {tx['id']} -> {inv['invoice_no']} ({conf}): {reason}")
                taken.add(inv["id"])
                created += 1
    log.info("Run complete: %s suggestions created", created)
    return created
