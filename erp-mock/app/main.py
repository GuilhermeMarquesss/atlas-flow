import os
from typing import Literal
import secrets
from time import monotonic
from uuid import UUID, uuid4

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(title="ERP fictício", docs_url=None, redoc_url=None, openapi_url=None)
token = os.environ["ERP_TOKEN"]
order_fields = "id, request_id, total_cents, created_at"


@app.middleware("http")
async def limit_body(request: Request, call_next):
    size = request.headers.get("content-length", "0")
    if "transfer-encoding" in request.headers or not size.isdigit() or len(size) > 5 or int(size) > 1024:
        return JSONResponse({"detail": "Corpo excede o limite ou tamanho desconhecido"}, 413)
    return await call_next(request)


@app.exception_handler(psycopg.Error)
async def database_error(request, exc):
    return JSONResponse({"detail": "Falha na operação do banco"}, 503)


def authenticate(auth: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    if not auth or not secrets.compare_digest(auth.credentials.encode(), token.encode()):
        raise HTTPException(401, "Acesso negado")


def connect():
    return psycopg.connect(host="db", dbname="purchases", user="erp", row_factory=dict_row,
                           connect_timeout=3, options="-c statement_timeout=5000")


def find(query, value):
    with connect() as db:
        row = db.execute(query, (value,)).fetchone()
        if not row:
            raise HTTPException(404, "Registro inexistente")
        return row


@app.get("/health")
def health():
    with connect() as db:
        db.execute("SELECT 1 FROM purchase_orders LIMIT 1")
    return {"status": "ok"}


protected = [Depends(authenticate)]


@app.get("/suppliers/{supplier_id}", dependencies=protected)
def supplier(supplier_id: str):
    return find("SELECT id, name, active FROM suppliers WHERE id=%s", supplier_id)


@app.get("/budgets/{department}", dependencies=protected)
def budget(department: str):
    return find("SELECT department, balance_cents FROM budgets WHERE department=%s", department)


@app.get("/requests/{request_id}", dependencies=protected)
def status(request_id: UUID):
    return find("SELECT id, external_id, status, version FROM purchase_requests WHERE id=%s", request_id)


@app.get("/purchase-orders/by-request/{request_id}", dependencies=protected)
def reconcile(request_id: UUID):
    return find(f"SELECT {order_fields} FROM purchase_orders WHERE request_id=%s", request_id)


class OrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID


def transition(db, request_id, previous, current, version, execution, start):
    result = db.execute("""
        UPDATE purchase_requests SET status=%s, version=version+1, updated_at=clock_timestamp()
        WHERE id=%s AND status=%s AND version=%s
    """, (current, request_id, previous, version))
    if result.rowcount != 1:
        raise HTTPException(409, "Estado alterado")
    db.execute("""
        INSERT INTO execution_events(correlation_id, workflow, execution_id, status, duration_ms)
        VALUES (%s,'erp.issue',%s,%s,%s)
    """, (request_id, execution, current, int((monotonic() - start) * 1000)))


@app.post("/purchase-orders", dependencies=protected)
def issue(body: OrderInput, idempotency_key: str = Header(pattern=r"^[a-zA-Z0-9._:-]{1,128}$")):
    start, execution = monotonic(), str(uuid4())
    ref = body.request_id
    with connect() as db:
        request = db.execute("""
            SELECT department, supplier_id, status, version FROM purchase_requests
            WHERE id=%s FOR UPDATE
        """, (ref,)).fetchone()
        if not request:
            raise HTTPException(404, "Solicitação inexistente")
        existing = db.execute(f"""
            SELECT {order_fields}, idempotency_key FROM purchase_orders
            WHERE request_id=%s OR idempotency_key=%s
        """, (ref, idempotency_key)).fetchone()
        if existing:
            if existing.pop("idempotency_key") == idempotency_key and existing["request_id"] == ref:
                return existing
            raise HTTPException(409, "Conflito de idempotência")
        if request["status"] != "APPROVED":
            raise HTTPException(409, "Solicitação sem aprovação")
        if not db.execute("SELECT active_supplier(%s) AS ok", (request["supplier_id"],)).fetchone()["ok"]:
            raise HTTPException(409, "Fornecedor bloqueado")
        total = db.execute("""
            SELECT sum(quantity::bigint * unit_cents) AS total FROM purchase_items WHERE request_id=%s
        """, (ref,)).fetchone()["total"]
        if not total or total > 2**63 - 1:
            raise HTTPException(422, "Total inválido")
        version = request["version"]
        transition(db, ref, "APPROVED", "PROCESSING", version, execution, start)
        debit = db.execute("""
            UPDATE budgets SET balance_cents=balance_cents-%s
            WHERE department=%s AND balance_cents >= %s
        """, (total, request["department"], total))
        if not debit.rowcount:
            raise HTTPException(409, "Saldo insuficiente")
        order = db.execute(f"""
            INSERT INTO purchase_orders(request_id, idempotency_key, total_cents) VALUES (%s,%s,%s)
            ON CONFLICT DO NOTHING RETURNING {order_fields}
        """, (ref, idempotency_key, total)).fetchone()
        if not order:
            raise HTTPException(409, "Chave já utilizada")
        transition(db, ref, "PROCESSING", "COMPLETED", version + 1, execution, start)
        return order


reviewers = {name: os.environ[f"APPROVER_{name.upper()}_TOKEN"] for name in ("ana", "bruno")}
if len({token, *reviewers.values()}) != 3 or any(len(key) < 32 for key in reviewers.values()):
    raise RuntimeError("Configure chaves individuais distintas para aprovação")


def identify_reviewer(auth: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    if auth:
        for name, key in reviewers.items():
            if secrets.compare_digest(auth.credentials.encode(), key.encode()):
                return name
    raise HTTPException(401, "Credencial de aprovação inválida")


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    decision: Literal["APPROVED", "REJECTED"]
    expected_version: int = Field(ge=1, le=2147483647)
    justification: str = Field(min_length=1, max_length=240, pattern=r"^[^\x00-\x1f\x7f]+$")


@app.post("/approvals/{request_id}")
def review(request_id: UUID, body: ReviewInput, actor: str = Depends(identify_reviewer)):
    with connect() as db:
        outcome = db.execute("""
            SELECT resolve_review(%s,%s,%s,%s,%s,%s) AS result
        """, (request_id, body.expected_version, actor, body.decision,
              body.justification, str(uuid4()))).fetchone()["result"]
    # A expiração precisa ser confirmada no banco antes da resposta HTTP 410.
    errors = {
        "MISSING": (404, "Solicitação inexistente"),
        "STALE": (409, "Decisão já registrada ou versão desatualizada"),
        "FORBIDDEN": (403, "Decisão não autorizada"),
        "BLOCKED": (409, "Fornecedor bloqueado ou orçamento insuficiente"),
        "EXPIRED": (410, "Prazo encerrado"),
    }
    if outcome in errors:
        raise HTTPException(*errors[outcome])
    return {"request_id": request_id, "status": outcome, "version": body.expected_version + 1}