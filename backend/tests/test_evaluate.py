from app.evaluate import calculate, classify_prediction
from app.models import PredictionRow


def row(method: str, invoice_no: str | None = None) -> PredictionRow:
    return {"method": method, "invoice_no": invoice_no}


def test_classify_prediction_handles_special_cases() -> None:
    assert classify_prediction(None) == "NONE"
    assert classify_prediction(row("duplicate", "INV-1001")) == "DUPLICATE"
    assert classify_prediction(row("llm", "INV-1002"), include_llm=False) == "NONE"


def test_calculate_reports_invoice_and_duplicate_quality() -> None:
    truth = {1: "INV-1001", 2: "INV-1002", 3: "DUPLICATE", 4: "NONE"}
    suggestions = {
        1: row("exact", "INV-1001"),
        2: row("fuzzy", "INV-WRONG"),
        3: row("duplicate", "INV-1001"),
    }

    metrics = calculate(truth, suggestions)

    assert metrics.accuracy == 0.75
    assert metrics.invoice_precision == 0.5
    assert metrics.invoice_recall == 0.5
    assert metrics.duplicate_precision == 1.0
    assert metrics.duplicate_recall == 1.0
