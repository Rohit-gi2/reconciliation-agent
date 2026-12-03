"""Ingest a bank file, then create match suggestions: exact -> fuzzy -> LLM. Nothing is auto-approved."""
import csv
import logging
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import cast

from rapidfuzz import fuzz, utils

from .db import audit, conn
from .llm import suggest_with_llm
from .models import (
    IdRow,
    InvoiceIdRow,
    InvoiceRow,
    MatchMethod,
    RejectedRow,
    TransactionRow,
)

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


def ingest(path: str | Path) -> None:
    """Load transactions from CSV (tx_date,payer,amount,reference). Safe to run twice on the same file."""
    name = Path(path).name
    with open(path, newline="") as f, conn() as c:
        for n, row in enumerate(csv.DictReader(f), start=1):
            tx_date = _required_csv_value(row, "tx_date")
            payer = _required_csv_value(row, "payer")
            amount = _required_csv_value(row, "amount")
            reference = row.get("reference") or None
            c.execute(
                """INSERT INTO transactions (tx_date, payer, amount, reference, source_file, row_no)
                   VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (source_file, row_no) DO NOTHING""",
                (date.fromisoformat(tx_date), payer, Decimal(amount), reference, name, n),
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


def llm_match(tx: TransactionRow, candidates: list[InvoiceRow]) -> MatchResult | None:
    suggestion = suggest_with_llm(tx, candidates)
    if suggestion is None:
        return None
    invoice, confidence = suggestion
    return invoice, round(confidence, 2), "llm", "AI selected this invoice from the local shortlist."


def run_matching() -> int:
    created = 0
    with conn() as c:
        txs = cast(
            list[TransactionRow],
            c.execute("SELECT * FROM transactions WHERE status='unmatched' ORDER BY id").fetchall(),
        )
        invoices = cast(
            list[InvoiceRow], c.execute("SELECT * FROM invoices WHERE status='open'").fetchall()
        )
        taken_rows = cast(
            list[InvoiceIdRow],
            c.execute(
                "SELECT invoice_id FROM suggestions WHERE status IN ('pending','approved')"
            ).fetchall(),
        )
        taken = {row["invoice_id"] for row in taken_rows}
        rejected_rows = cast(
            list[RejectedRow],
            c.execute(
                "SELECT transaction_id, invoice_id FROM suggestions WHERE status='rejected'"
            ).fetchall(),
        )
        rejected = {(row["transaction_id"], row["invoice_id"]) for row in rejected_rows}

        for tx in txs:
            candidates = [i for i in invoices if (tx["id"], i["id"]) not in rejected]
            result = (exact_match(tx, candidates) or fuzzy_match(tx, candidates)
                      or llm_match(tx, candidates))
            if result is None:
                c.execute("UPDATE transactions SET status='unresolved' WHERE id=%s", (tx["id"],))
                audit(c, "system", "unresolved", "transaction", tx["id"], "No candidate invoice found")
                continue
            inv, conf, method, reason = result
            if inv["id"] in taken:
                method, conf = "duplicate", min(conf, 0.30)
                reason = f"Invoice {inv['invoice_no']} already has a match: possible duplicate payment. {reason}"
            row = cast(IdRow | None, c.execute(
                """INSERT INTO suggestions (transaction_id, invoice_id, method, confidence, reason)
                   VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                (tx["id"], inv["id"], method, conf, reason)).fetchone())
            if row is not None:
                c.execute("UPDATE transactions SET status='suggested' WHERE id=%s", (tx["id"],))
                audit(c, method, "suggested", "suggestion", row["id"],
                      f"tx {tx['id']} -> {inv['invoice_no']} ({conf}): {reason}")
                taken.add(inv["id"])
                created += 1
    log.info("Run complete: %s suggestions created", created)
    return created
