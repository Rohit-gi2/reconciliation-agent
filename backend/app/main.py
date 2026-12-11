import hashlib
import json
import os
import re
from pathlib import Path
from typing import Literal, cast

import pika
from fastapi import APIRouter, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.trustedhost import TrustedHostMiddleware
from tenacity import retry, stop_after_attempt, wait_exponential

from .db import DbRow, audit, conn
from .models import StatusCountRow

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
def suggestions(status: str = "pending") -> list[DbRow]:
    with conn() as c:
        return c.execute(
            """SELECT s.id, s.method, s.confidence, s.reason, s.status,
                      t.payer, t.amount AS tx_amount, t.tx_date, t.reference,
                      i.invoice_no, i.customer, i.amount AS inv_amount, i.due_date
               FROM suggestions s
               JOIN transactions t ON t.id = s.transaction_id
               JOIN invoices i ON i.id = s.invoice_id
               WHERE s.status = %s
               ORDER BY s.confidence ASC, s.id""",
            (status,),
        ).fetchall()


class Decision(BaseModel):
    decision: Literal["approved", "rejected", "flagged"]
    note: str | None = None


@api.post("/suggestions/{sid}/decision")
def decide(sid: int, body: Decision) -> dict[str, bool]:
    with conn() as c:
        s = c.execute("SELECT * FROM suggestions WHERE id=%s AND status='pending' FOR UPDATE",
                      (sid,)).fetchone()
        if not s:
            raise HTTPException(404, "Suggestion not found or already decided")
        if body.decision == "approved":
            paid_invoice = c.execute(
                "UPDATE invoices SET status='paid' WHERE id=%s AND status='open' RETURNING id",
                (s["invoice_id"],),
            ).fetchone()
            if paid_invoice is None:
                raise HTTPException(409, "Invoice is already paid. Reject or flag this suggestion.")
        c.execute("UPDATE suggestions SET status=%s, note=%s, decided_at=now() WHERE id=%s",
                  (body.decision, body.note, sid))
        tx_status = {"approved": "matched", "rejected": "unmatched", "flagged": "flagged"}[body.decision]
        c.execute("UPDATE transactions SET status=%s WHERE id=%s", (tx_status, s["transaction_id"]))
        audit(c, "reviewer", body.decision, "suggestion", sid, body.note or "")
    return {"ok": True}


@api.get("/summary")
def summary() -> dict[str, dict[str, object]]:
    with conn() as c:
        tx = cast(list[StatusCountRow], c.execute(
            "SELECT status, count(*)::int AS n FROM transactions GROUP BY status"
        ).fetchall())
        sg = cast(list[StatusCountRow], c.execute(
            "SELECT status, count(*)::int AS n FROM suggestions GROUP BY status"
        ).fetchall())
    return {"transactions": {r["status"]: r["n"] for r in tx},
            "suggestions": {r["status"]: r["n"] for r in sg}}


@api.get("/audit-log")
def audit_log(limit: int = 200) -> list[DbRow]:
    with conn() as c:
        return c.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT %s", (limit,)).fetchall()


app.include_router(api)
