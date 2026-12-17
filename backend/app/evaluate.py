"""Evaluate reconciliation suggestions against the generated answer key.

Run inside Docker after processing the generated bank file:
    python -m app.evaluate
"""
import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from sqlalchemy import text

from .db import session_scope
from .models import EvaluationRow, PredictionRow

GroundTruth = dict[int, str]
Suggestions = dict[int, PredictionRow]


@dataclass
class Metrics:
    total: int = 0
    correct: int = 0
    expected_invoices: int = 0
    predicted_invoices: int = 0
    correct_invoices: int = 0
    expected_duplicates: int = 0
    predicted_duplicates: int = 0
    correct_duplicates: int = 0

    @staticmethod
    def ratio(numerator: int, denominator: int) -> float:
        return numerator / denominator if denominator else 0.0

    @property
    def accuracy(self) -> float:
        return self.ratio(self.correct, self.total)

    @property
    def invoice_precision(self) -> float:
        return self.ratio(self.correct_invoices, self.predicted_invoices)

    @property
    def invoice_recall(self) -> float:
        return self.ratio(self.correct_invoices, self.expected_invoices)

    @property
    def duplicate_precision(self) -> float:
        return self.ratio(self.correct_duplicates, self.predicted_duplicates)

    @property
    def duplicate_recall(self) -> float:
        return self.ratio(self.correct_duplicates, self.expected_duplicates)


def load_ground_truth(path: str | Path) -> GroundTruth:
    with open(path, newline="") as file:
        return {int(row["row_no"]): row["expected_invoice"] for row in csv.DictReader(file)}


def classify_prediction(row: PredictionRow | None, include_llm: bool = True) -> str:
    """Return an invoice number, DUPLICATE, or NONE for one transaction."""
    if not row or (row["method"] == "llm" and not include_llm):
        return "NONE"
    if row["method"] == "duplicate":
        return "DUPLICATE"
    return row["invoice_no"] or "NONE"


def calculate(
    truth: GroundTruth,
    suggestions: Suggestions,
    include_llm: bool = True,
) -> Metrics:
    metrics = Metrics(total=len(truth))
    for row_no, expected in truth.items():
        predicted = classify_prediction(suggestions.get(row_no), include_llm)
        metrics.correct += predicted == expected

        if expected.startswith("INV-"):
            metrics.expected_invoices += 1
        if predicted.startswith("INV-"):
            metrics.predicted_invoices += 1
        if expected.startswith("INV-") and predicted == expected:
            metrics.correct_invoices += 1

        if expected == "DUPLICATE":
            metrics.expected_duplicates += 1
        if predicted == "DUPLICATE":
            metrics.predicted_duplicates += 1
        if expected == predicted == "DUPLICATE":
            metrics.correct_duplicates += 1
    return metrics


def fetch_suggestions(source_file: str, approved_only: bool = False) -> Suggestions:
    status_filter = "AND s.status = 'approved'" if approved_only else ""
    statement = text(
        f"""SELECT DISTINCT ON (t.id)
                       t.row_no, s.method, s.status, i.invoice_no
                FROM transactions t
                LEFT JOIN suggestions s ON s.transaction_id = t.id {status_filter}
                LEFT JOIN invoices i ON i.id = s.invoice_id
                WHERE t.source_file = :source_file
                   OR right(t.source_file, length(:source_file)) = :source_file
                ORDER BY t.id,
                         CASE s.status
                           WHEN 'approved' THEN 0
                           WHEN 'pending' THEN 1
                           WHEN 'flagged' THEN 2
                           ELSE 3
                         END,
                         s.id DESC NULLS LAST"""
    )
    # Keep PostgreSQL DISTINCT ON here; its ordering determines the chosen suggestion per transaction.
    with session_scope() as session:
        rows = cast(
            list[EvaluationRow],
            session.execute(
                statement,
                {"source_file": source_file},
            ).mappings().all(),
        )
    return {row["row_no"]: row for row in rows}


def print_report(label: str, metrics: Metrics) -> None:
    def pct(value: float) -> str:
        return f"{value:.1%}"

    print(f"\n{label}")
    print(f"  Overall accuracy:    {pct(metrics.accuracy)} ({metrics.correct}/{metrics.total})")
    print(f"  Invoice precision:   {pct(metrics.invoice_precision)}")
    print(f"  Invoice recall:      {pct(metrics.invoice_recall)}")
    print(f"  Duplicate precision: {pct(metrics.duplicate_precision)}")
    print(f"  Duplicate recall:    {pct(metrics.duplicate_recall)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate reconciliation suggestions")
    parser.add_argument("--ground-truth", default="/data/ground_truth.csv")
    parser.add_argument("--source-file", default="bank_transactions.csv")
    parser.add_argument(
        "--approved-only",
        action="store_true",
        help="evaluate only human-approved suggestions instead of every system suggestion",
    )
    args = parser.parse_args()

    ground_truth_arg = cast(str, args.ground_truth)
    source_file = cast(str, args.source_file)
    approved_only = cast(bool, args.approved_only)
    truth_path = Path(ground_truth_arg)
    if not truth_path.exists():
        parser.error(f"ground-truth file not found: {truth_path}")

    truth = load_ground_truth(truth_path)
    suggestions = fetch_suggestions(source_file, approved_only)
    print(f"Evaluating {len(truth)} rows from {source_file}")
    print_report("Stored results excluding LLM suggestions", calculate(truth, suggestions, include_llm=False))
    print_report("All stored results", calculate(truth, suggestions))


if __name__ == "__main__":
    main()
