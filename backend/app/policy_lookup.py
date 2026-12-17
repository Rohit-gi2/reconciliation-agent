from decimal import Decimal
from pathlib import Path
from typing import TypedDict

POLICY_DIR = Path(__file__).with_name("policies")


class ReviewPolicy(TypedDict):
    source: str
    guidance: str


def retrieve_policy(shortfall: Decimal, possible_duplicate: bool) -> ReviewPolicy | None:
    """Select a demo policy using locally computed payment evidence."""
    if possible_duplicate:
        policy_file = "duplicate-payment.md"
    elif Decimal("0") < shortfall <= Decimal("20"):
        policy_file = "bank-fee.md"
    elif shortfall > Decimal("20"):
        policy_file = "partial-payment.md"
    else:
        return None

    title, _, guidance = (POLICY_DIR / policy_file).read_text(encoding="utf-8").partition("\n")
    return {"source": title.removeprefix("# ").strip(), "guidance": guidance.strip()}
