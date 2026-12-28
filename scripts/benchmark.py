"""Carga local pelo webhook real, com valores fictícios de um centavo."""
import argparse
import json
import math
import platform
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description="Medir ingestão e processamento sem anexos")
parser.add_argument("--count", type=int, choices=range(1, 101), default=20, metavar="1..100")
parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
args = parser.parse_args()
env = dict(line.split("=", 1) for line in (root / ".env").read_text().splitlines() if "=" in line)
sample = json.loads((root / "fixtures/requests/low-risk.json").read_text(encoding="utf8"))
batch = "LOAD-" + uuid4().hex + "-"


def docker(*args):
    return subprocess.check_output(["docker", *args], cwd=root, text=True).strip()


def submit(index):
    body = sample | {"department": "LAB", "external_id": batch + str(index),
                     "items": [{"sku": "LOAD", "quantity": 1, "unit_cents": 1}]}
    request = Request("http://127.0.0.1:5678/webhook/atlas/requests",
                      json.dumps(body).encode(), {"Content-Type": "application/json",
                                                  "X-Atlas-Key": env["WEBHOOK_TOKEN"]})
    start = time.perf_counter()
    try:
        with urlopen(request, timeout=30) as response:
            if response.status == 202 and json.load(response).get("request_id"):
                return (time.perf_counter() - start) * 1000
    except (URLError, TimeoutError, ValueError):
        return None


def percentile(values):
    ordered = sorted(values)
    return {f"p{q}": round(ordered[math.ceil(len(values)*q/100)-1], 2) if values else None
            for q in (50, 95)}


started = datetime.now(timezone.utc)
with ThreadPoolExecutor(args.workers) as pool:
    accepted = [ms for ms in pool.map(submit, range(args.count)) if ms is not None]
deadline = time.monotonic() + 120
while True:
    rows = docker("compose", "exec", "-T", "db", "psql", "-U", "postgres", "-d", "purchases",
                  "-Atc", f"""
        SELECT extract(epoch FROM r.updated_at-r.created_at)*1000,
            EXISTS(SELECT FROM notification_events e WHERE e.request_id=r.id
                AND e.kind='COMPLETED' AND e.sent_at IS NOT NULL)
        FROM purchase_requests r JOIN purchase_orders o ON o.request_id=r.id
        WHERE r.source='webhook' AND r.external_id LIKE '{batch}%' AND r.status='COMPLETED'
    """).splitlines()
    sent = sum(row.endswith("|t") for row in rows)
    if sent == args.count or time.monotonic() >= deadline:
        break
    time.sleep(2)

report = {
    "inicio_utc": started.isoformat(), "lote": batch,
    "sistema": platform.system(), "python": platform.python_version(),
    "docker_servidor_cpu_bytes": docker("info", "--format", "{{.ServerVersion}} {{.NCPU}} {{.MemTotal}}"),
    "requisicoes": args.count, "concorrencia": args.workers, "aceitas": len(accepted),
    "concluidas": len(rows), "envios_confirmados": sent,
    "sucesso_percentual": round(len(rows)*100/args.count, 2),
    "http_202_ms": percentile(accepted),
    "registro_ate_conclusao_ms": percentile([float(row.split("|")[0]) for row in rows]),
}
print(json.dumps(report, indent=2))
raise SystemExit(0 if len(accepted) == len(rows) == sent == args.count else 1)
