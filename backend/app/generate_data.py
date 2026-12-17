"""Seed invoices into Postgres and write a synthetic bank file plus its answer key.

Run: docker compose run --rm api python -m app.generate_data
Outputs (in the shared /data volume): bank_transactions.csv, ground_truth.csv
"""
import csv
import random
from datetime import date, timedelta
from decimal import Decimal
from typing import TypedDict

from faker import Faker
from sqlalchemy import text

from .db import session_scope
from .orm_models import Invoice

fake = Faker()
Faker.seed(7)
random.seed(7)


class GeneratedInvoice(TypedDict):
    no: str
    customer: str
    amount: Decimal
    issue: date
    due: date


class GeneratedTransaction(TypedDict):
    tx_date: date
    payer: str
    amount: Decimal
    reference: str
    expected: str


def make_transaction(
    invoice: GeneratedInvoice,
    *,
    payer: str | None = None,
    amount: Decimal | None = None,
    reference: str | None = None,
) -> GeneratedTransaction:
    return {
        "tx_date": invoice["due"] + timedelta(days=random.randint(-3, 10)),
        "payer": payer if payer is not None else invoice["customer"],
        "amount": amount if amount is not None else invoice["amount"],
        "reference": reference if reference is not None else invoice["no"],
        "expected": invoice["no"],
    }


def make_unknown_transaction(today: date) -> GeneratedTransaction:
    return {
        "tx_date": today - timedelta(days=random.randint(1, 20)),
        "payer": fake.company(),
        "amount": Decimal(str(round(random.uniform(8000, 20000), 2))),
        "reference": "",
        "expected": "NONE",
    }


def main() -> None:
    today = date.today()
    invoices: list[GeneratedInvoice] = []
    for i in range(1, 101):
        issue = today - timedelta(days=random.randint(35, 90))
        invoices.append({"no": f"INV-{1000 + i}", "customer": fake.company(),
                         "amount": Decimal(str(round(random.uniform(200, 5000), 2))),
                         "issue": issue, "due": issue + timedelta(days=30)})

    rows: list[GeneratedTransaction] = []
    rows += [make_transaction(v) for v in invoices[0:50]]
    rows += [
        make_transaction(v, reference=v["no"].replace("INV", "1NV"))
        for v in invoices[50:60]
    ]
    rows += [
        make_transaction(
            v,
            payer=v["customer"].upper().split(",")[0].replace(" LLC", "").replace(" INC", ""),
            reference="",
        )
        for v in invoices[60:70]
    ]
    rows += [make_transaction(v, amount=v["amount"] - 15) for v in invoices[70:75]]
    rows += [
        make_transaction(v, amount=(v["amount"] / 2).quantize(Decimal("0.01")))
        for v in invoices[75:80]
    ]
    rows += [r.copy() for r in rows[0:5]]
    rows += [make_unknown_transaction(today) for _ in range(5)]
    random.shuffle(rows)

    # The first occurrence is the payment; a later identical payment is the duplicate.
    # Assign this after shuffling so the answer key agrees with processing order.
    seen_invoices: set[str] = set()
    for row in rows:
        expected = row["expected"]
        if expected.startswith("INV-"):
            if expected in seen_invoices:
                row["expected"] = "DUPLICATE"
            else:
                seen_invoices.add(expected)

    with session_scope() as session:
        session.execute(
            text("TRUNCATE invoices, transactions, suggestions, audit_log RESTART IDENTITY CASCADE")
        )
        session.add_all(
            [
                Invoice(
                    invoice_no=invoice["no"],
                    customer=invoice["customer"],
                    amount=invoice["amount"],
                    issue_date=invoice["issue"],
                    due_date=invoice["due"],
                )
                for invoice in invoices
            ]
        )

    with open("/data/bank_transactions.csv", "w", newline="") as f, \
         open("/data/ground_truth.csv", "w", newline="") as g:
        w, gt = csv.writer(f), csv.writer(g)
        w.writerow(["tx_date", "payer", "amount", "reference"])
        gt.writerow(["row_no", "expected_invoice"])
        for n, r in enumerate(rows, start=1):
            w.writerow([r["tx_date"], r["payer"], r["amount"], r["reference"]])
            gt.writerow([n, r["expected"]])
    print(f"Seeded {len(invoices)} invoices, wrote {len(rows)} transactions to /data/bank_transactions.csv")


if __name__ == "__main__":
    main()
