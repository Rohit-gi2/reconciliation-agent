"""Ask the model to compare a small set of locally prepared candidates."""
import json
import logging
import os
from typing import cast

from openai import OpenAI, OpenAIError
from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageParam,
    ChatCompletionToolParam,
)
from pydantic import BaseModel, Field, ValidationError
from rapidfuzz import fuzz, utils

from .models import InvoiceRow, TransactionRow

log = logging.getLogger("llm")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

TOOLS: list[ChatCompletionToolParam] = [{
    "type": "function",
    "function": {
        "name": "list_candidates",
        "description": "List the precomputed match evidence for this payment.",
    },
}]


class LlmSuggestion(BaseModel):
    candidate: int | None = Field(strict=True)
    confidence: float = Field(ge=0, le=1, strict=True)


def candidate_evidence(
    tx: TransactionRow, invoices: list[InvoiceRow]
) -> tuple[list[InvoiceRow], list[dict[str, int | float | bool]]]:
    """Keep raw names, references, amounts, dates and database IDs in the worker."""
    evidence: list[tuple[InvoiceRow, float, bool]] = []
    reference = (tx["reference"] or "").strip().upper()
    for invoice in invoices:
        similarity = fuzz.token_set_ratio(tx["payer"], invoice["customer"], processor=utils.default_process)
        same_reference = bool(reference) and reference == invoice["invoice_no"].strip().upper()
        if same_reference or similarity >= 60:
            evidence.append((invoice, similarity, same_reference))
    evidence.sort(key=lambda row: (row[2], row[1]), reverse=True)

    shortlist: list[InvoiceRow] = []
    features: list[dict[str, int | float | bool]] = []
    for number, (invoice, similarity, same_reference) in enumerate(evidence[:8], start=1):
        shortlist.append(invoice)
        features.append({
            "candidate": number,
            "name_similarity_percent": round(similarity),
            "reference_matches": same_reference,
            "payment_to_invoice_ratio": round(float(tx["amount"] / invoice["amount"]), 2)
            if invoice["amount"] > 0 else 0,
            "days_from_due_date": (tx["tx_date"] - invoice["due_date"]).days,
        })
    return shortlist, features


def suggest_with_llm(
    tx: TransactionRow, invoices: list[InvoiceRow]
) -> tuple[InvoiceRow, float] | None:
    api_key = os.getenv("GEMINI_API_KEY")
    if os.getenv("ENABLE_LLM") != "true" or not api_key:
        return None

    shortlist, features = candidate_evidence(tx, invoices)
    if not shortlist:
        return None

    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": (
            "Use list_candidates to compare proposed invoice matches. "
            "If the evidence is insufficient, return a null candidate. "
            'Return JSON: {"candidate": <number or null>, "confidence": <0 to 1>}.'
        )},
        {"role": "user", "content": "Review the candidate evidence for this payment."},
    ]
    with OpenAI(api_key=api_key, base_url=GEMINI_BASE_URL, timeout=20.0) as client:
        try:
            response = client.chat.completions.create(
                model=MODEL, messages=messages, tools=TOOLS,
                tool_choice={"type": "function", "function": {"name": "list_candidates"}},
            )
            if not response.choices:
                return None
            message = response.choices[0].message
            calls = message.tool_calls or []
            if len(calls) != 1:
                return None
            call = calls[0]
            if call.type != "function" or call.function.name != "list_candidates":
                return None
            messages.append(cast(
                ChatCompletionAssistantMessageParam, message.model_dump(exclude_none=True)
            ))
            messages.append({
                "role": "tool", "tool_call_id": call.id,
                "content": json.dumps({"candidates": features}),
            })
            response = client.chat.completions.create(
                model=MODEL, messages=messages, response_format={"type": "json_object"},
            )
            if not response.choices:
                return None
            result = LlmSuggestion.model_validate_json(response.choices[0].message.content or "")
        except (OpenAIError, ValidationError):
            log.warning("AI suggestion unavailable")
            return None

    if result.candidate is None or not 1 <= result.candidate <= len(shortlist):
        return None
    return shortlist[result.candidate - 1], result.confidence
