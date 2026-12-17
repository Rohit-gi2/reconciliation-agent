import hashlib
import json
import os
import re
from pathlib import Path
from typing import Literal

import pika
from fastapi import APIRouter, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select, update
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.trustedhost import TrustedHostMiddleware
from tenacity import retry, stop_after_attempt, wait_exponential

from .db import audit, session_scope
from .orm_models import AuditLog, Invoice, Suggestion, Transaction

app = FastAPI(title="Reconciliation API")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
api = APIRouter(prefix="/api")
UPLOADS = Path("/data/uploads")
MAX_CSV_BYTES = 1024 * 1024
LOCAL_ORIGINS = {
    f"http://{host}:{port}"
    for host in ("localhost", "127.0.0.1")
    for port in (5173, 8000, 8080)
}


@app.middleware("http")
async def reject_cross_site_writes(request: Request, call_next: RequestResponseEndpoint) -> Response:
    origin = request.headers.get("origin")
    if request.method == "POST" and origin is not None and origin not in LOCAL_ORIGINS:
        return JSONResponse({"detail": "Cross-site requests are disabled."}, status_code=403)
    return await call_next(request)


@retry(stop=stop_after_attempt(5), wait=wait_exponential(min=1, max=8), reraise=True)
def publish(message: dict[str, str]) -> None:
    c = pika.BlockingConnection(pika.URLParameters(os.environ["RABBITMQ_URL"]))
    ch = c.channel()
    ch.queue_declare("reconcile", durable=True)
    ch.basic_publish("", "reconcile", json.dumps(message),
                     pika.BasicProperties(delivery_mode=2))
    c.close()


@api.post("/webhook/bank-file")
async def bank_file(file: UploadFile = File(...)) -> dict[str, str]:
    """Webhook: a new bank file arrives, gets saved, and a job is queued."""
    filename = file.filename or ""
    if not re.fullmatch(r"[A-Za-z0-9_ -][A-Za-z0-9_. -]{0,115}\.csv", filename, re.IGNORECASE):
        raise HTTPException(400, "Choose a CSV with a simple filename.")
    content = await file.read(MAX_CSV_BYTES + 1)
    if len(content) > MAX_CSV_BYTES:
        raise HTTPException(413, "Bank CSV files must be 1 MiB or smaller.")
    UPLOADS.mkdir(parents=True, exist_ok=True)
    # The filename and content hash let the worker recognize a repeated upload.
    path = UPLOADS / f"{hashlib.sha256(content).hexdigest()[:12]}_{filename}"
    path.write_bytes(content)
    publish({"path": str(path)})
    return {"queued": path.name}


@api.get("/suggestions")
def suggestions(status: str = "pending") -> list[dict[str, object]]:
    statement = (
        select(
            Suggestion.id,
            Suggestion.method,
            Suggestion.confidence,
            Suggestion.reason,
            Suggestion.status,
            Transaction.payer,
            Transaction.amount.label("tx_amount"),
            Transaction.tx_date,
            Transaction.reference,
            Invoice.invoice_no,
            Invoice.customer,
            Invoice.amount.label("inv_amount"),
            Invoice.due_date,
        )
        .join(Transaction, Transaction.id == Suggestion.transaction_id)
        .join(Invoice, Invoice.id == Suggestion.invoice_id)
        .where(Suggestion.status == status)
        .order_by(Suggestion.confidence.asc(), Suggestion.id)
    )
    with session_scope() as session:
        return [dict(row) for row in session.execute(statement).mappings().all()]


class Decision(BaseModel):
    decision: Literal["approved", "rejected", "flagged"]
    note: str | None = None


@api.post("/suggestions/{sid}/decision")
def decide(sid: int, body: Decision) -> dict[str, bool]:
    with session_scope() as session:
        suggestion = session.scalar(
            select(Suggestion)
            .where(Suggestion.id == sid, Suggestion.status == "pending")
            .with_for_update()
        )
        if suggestion is None:
            raise HTTPException(404, "Suggestion not found or already decided")
        if body.decision == "approved":
            invoice = session.get(Invoice, suggestion.invoice_id, with_for_update=True)
            if invoice is None or invoice.status != "open":
                raise HTTPException(409, "Invoice is already paid. Reject or flag this suggestion.")
            payment_amount = session.execute(
                select(Transaction.amount).where(Transaction.id == suggestion.transaction_id)
            ).scalar_one()
            if payment_amount < invoice.amount:
                raise HTTPException(409, "Payment is less than the invoice amount. Flag it for review.")
            invoice.status = "paid"
        session.execute(
            update(Suggestion)
            .where(Suggestion.id == sid)
            .values(status=body.decision, note=body.note, decided_at=func.now())
        )
        tx_status = {"approved": "matched", "rejected": "unmatched", "flagged": "flagged"}[body.decision]
        session.execute(
            update(Transaction)
            .where(Transaction.id == suggestion.transaction_id)
            .values(status=tx_status)
        )
        audit(session, "reviewer", body.decision, "suggestion", sid, body.note or "")
    return {"ok": True}


@api.get("/summary")
def summary() -> dict[str, dict[str, int]]:
    with session_scope() as session:
        tx = session.execute(
            select(Transaction.status, func.count().label("n")).group_by(Transaction.status)
        ).all()
        sg = session.execute(
            select(Suggestion.status, func.count().label("n")).group_by(Suggestion.status)
        ).all()
    return {
        "transactions": {status: count for status, count in tx},
        "suggestions": {status: count for status, count in sg},
    }


@api.get("/audit-log")
def audit_log(limit: int = 200) -> list[dict[str, object]]:
    statement = (
        select(
            AuditLog.id,
            AuditLog.ts,
            AuditLog.actor,
            AuditLog.action,
            AuditLog.entity,
            AuditLog.entity_id,
            AuditLog.detail,
        )
        .order_by(AuditLog.id.desc())
        .limit(limit)
    )
    with session_scope() as session:
        return [dict(row) for row in session.execute(statement).mappings().all()]


app.include_router(api)
