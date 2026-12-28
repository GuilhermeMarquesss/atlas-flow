"""Demonstração isolada com ERP instrumentado e dados descartáveis."""
import argparse
import json
import os
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns
import subprocess
import sys
import time
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

root = Path(__file__).resolve().parents[1]
folder = root / ".demo"
env = dict(os.environ, COMPOSE_PROJECT_NAME="atlas-flow-demo",
           COMPOSE_FILE=str(folder / "compose.yaml"), ATLAS_TEST_PORT_PREFIX="2")
for entry in (root / ".env.example").read_text().splitlines():
    if "=" in entry:
        env.pop(entry.split("=")[0], None)


def run(*args):
    subprocess.run(args, check=True, cwd=folder, env=env)


def start():
    if not folder.exists():
        folder.mkdir()
        for name in ["scripts", "database", "erp-mock", "fixtures", "workflows"]:
            copytree(root / name, folder / name, ignore=ignore_patterns(".env", "__pycache__"))
        copy2(root / ".env.example", folder)
        app = folder / "erp-mock/app"
        copy2(root / "tests/integration/faults.py", app)
        with (app / "main.py").open("a", encoding="utf8") as out:
            out.write("\nfrom .faults import install_faults\ninstall_faults(app, connect)\n")
        compose = (root / "compose.yaml").read_text(encoding="utf8")
        for port in ("5678", "8000", "8025"):
            compose = compose.replace(f"127.0.0.1:{port}:", f"127.0.0.1:2{port}:")
        (folder / "compose.yaml").write_text(compose, encoding="utf8")
    run(sys.executable, "scripts/setup.py")
    run("docker", "compose", "up", "-d", "--build", "--wait", "--wait-timeout", "240",
        "n8n", "erp", "mailpit")
    if not (folder / ".installed").exists():
        run(sys.executable, "scripts/import_workflows.py", "--replace")
        (folder / ".installed").touch()
    print("Editor http://localhost:25678 | Mailpit http://localhost:28025")


def request(url, key, body=None):
    values = dict(line.split("=", 1) for line in (folder / ".env").read_text().splitlines() if "=" in line)
    headers = {"Content-Type": "application/json"}
    if key == "WEBHOOK_TOKEN":
        headers["X-Atlas-Key"] = values[key]
    else:
        headers["Authorization"] = "Bearer " + values[key]
    data = json.dumps(body).encode() if body else None
    with urlopen(Request("http://127.0.0.1:" + url, data, headers), timeout=30) as response:
        return json.load(response)


def scenario(mode, ref):
    if mode == "aprovar":
        if not ref:
            raise SystemExit("Informe o UUID da revisão")
        request(f"28000/approvals/{ref}", "APPROVER_BRUNO_TOKEN",
                dict(decision="APPROVED", expected_version=3, justification="Material conferido"))
    else:
        body = json.loads((folder / "fixtures/requests/low-risk.json").read_text(encoding="utf8"))
        tag = "FAULT-TIMEOUT-" if mode == "falha" else "DEMO-"
        body.update(external_id=tag+uuid4().hex, requester="ana", department="LAB")
        if mode == "revisao":
            body["items"][0]["unit_cents"] = 125000
        ref = UUID(request("25678/webhook/atlas/requests", "WEBHOOK_TOKEN", body)["request_id"])
    print(f"Solicitação {ref}", flush=True)
    expected = "PENDING_APPROVAL" if mode == "revisao" else "COMPLETED"
    for _ in range(60):
        result = request(f"28000/requests/{ref}", "ERP_TOKEN")
        if result["status"] == expected:
            break
        time.sleep(1)
    else:
        raise SystemExit(f"Estado observado {result['status']}")
    if mode == "falha":
        for _ in range(30):
            found = subprocess.check_output(["docker", "compose", "exec", "-T", "db", "psql",
                "-U", "postgres", "-d", "purchases", "-Atc",
                f"SELECT count(*) FROM retry_jobs WHERE request_id='{ref}' AND "
                "operation='ORDER' AND attempts=2 AND state='DONE'"], cwd=folder, env=env)
            if found.strip() == b"1":
                break
            time.sleep(1)
        else:
            raise SystemExit("Reconciliação ainda não comprovada")
    run("docker", "compose", "exec", "-T", "db", "psql", "-U", "postgres", "-d", "purchases",
        "-P", "pager=off", "-c", f"""
        SELECT workflow,execution_id,status FROM execution_events
        WHERE correlation_id='{ref}' ORDER BY created_at;
        SELECT j.operation,h.attempt,h.outcome FROM retry_jobs j JOIN retry_history h ON j.id=h.job_id
        WHERE j.request_id='{ref}' ORDER BY h.event_time;
        SELECT count(*) AS pedidos,sum(total_cents) AS centavos FROM purchase_orders
        WHERE request_id='{ref}';
        """)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modo", choices=["iniciar","automatica","revisao","aprovar","falha","parar"])
    parser.add_argument("uuid", type=UUID, nargs="?")
    args = parser.parse_args()
    if args.modo == "iniciar":
        start()
    elif args.modo == "parar":
        run("docker", "compose", "stop")
    else:
        scenario(args.modo, args.uuid)
