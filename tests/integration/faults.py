"""Middleware exclusivo da cópia temporária do ERP. Nunca empacotado no serviço normal."""
import asyncio


def install_faults(app, connect):
    @app.middleware("http")
    async def simulate(request, call_next):
        if request.method != "POST" or request.url.path != "/purchase-orders":
            return await call_next(request)
        key = request.headers.get("Idempotency-Key", "")
        if not key.startswith("atlas-"):
            return await call_next(request)
        with connect() as db:
            row = db.execute("SELECT external_id FROM purchase_requests WHERE id::text=%s",
                             (key[6:],)).fetchone()
        name = row["external_id"] if row else ""
        if name.startswith("FAULT-CONFLICT-"):
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "Conflito simulado"}, 409)
        response = await call_next(request)
        if name.startswith("FAULT-TIMEOUT-") and response.status_code == 200:
            # O contexto da conexão já confirmou a transação. O HTTP Request aguarda 8 s.
            await asyncio.sleep(12)
        return response
