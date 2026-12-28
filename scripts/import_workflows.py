import argparse
import re
import json
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description="Importar automações locais do Atlas Flow")
parser.add_argument("--replace", action="store_true", help="Atualizar os IDs do Atlas existentes")
parser.add_argument('--approval-only', action='store_true', help='Instalar somente 04, 06 e SMTP sobre a fase 3')
args = parser.parse_args()
env = dict(line.split("=", 1) for line in (root / ".env").read_text().splitlines() if "=" in line)
compose = ["docker", "compose"]


def run(*args, **kwargs):
    return subprocess.run([*compose, *args], cwd=root, check=True, **kwargs)


workflows = [json.loads(path.read_text(encoding="utf8")) for path in
             sorted((root / "workflows").glob("*.json"), reverse=True)]
# O fluxo 08 chama 03 e 05. Publique os destinos primeiro.
workflows.sort(key=lambda workflow: workflow["id"] == "atlasRecover0008")
# Injeta apenas o nome do modelo. O acesso às variáveis do host permanece bloqueado.
model = env.get("OLLAMA_MODEL", "qwen2.5:3b")
if not re.fullmatch(r"[A-Za-z0-9._:/-]{1,100}", model):
    raise SystemExit("Nome de modelo inválido")
for workflow in workflows:
    if workflow["id"] == "atlasDocFlow0002":
        for node in workflow["nodes"]:
            params = node["parameters"]
            if "jsCode" in params:
                params["jsCode"] = params["jsCode"].replace('"qwen2.5:3b"', json.dumps(model))

credentials = [
    dict(id="atlasMailAuth006", name="Atlas Mailpit", type="smtp",
         data=dict(host="mailpit", port=1025, secure=False, disableStartTls=True,
                   user="", password="", hostName="atlas.local")),
    dict(id="atlasDbAccess002", name="Atlas Compras", type="postgres",
         data=dict(host="db", port=5432, database="purchases", user="intake",
                   password=env["INTAKE_PASSWORD"], ssl="disable")),
    dict(id="atlasErpAuth0002", name="Atlas ERP", type="httpHeaderAuth",
         data=dict(name="Authorization", value="Bearer " + env["ERP_TOKEN"])),
    dict(id="atlasHookAuth002", name="Atlas Entrada", type="httpHeaderAuth",
         data=dict(name="X-Atlas-Key", value=env["WEBHOOK_TOKEN"])),
]
if args.approval_only:
    workflows = [w for w in workflows if w["id"] in ("atlasReviewFlow4", "atlasMailFlow006")]
    credentials = [c for c in credentials if c["type"] == "smtp"]
if not args.replace:
    query = """SELECT EXISTS(SELECT FROM workflow_entity WHERE id LIKE 'atlas%'
               UNION ALL SELECT FROM credentials_entity WHERE id LIKE 'atlas%')"""
    check = run("exec", "-T", "db", "psql", "-U", "postgres", "-d", "n8n", "-Atc", query,
                capture_output=True)
    if check.stdout.strip() != b"f":
        raise SystemExit("Atlas já instalado. Revise as alterações locais antes de usar --replace.")

for kind, records in [("credentials", credentials), ("workflow", workflows)]:
    # Arquivo privado em memória. Nenhum segredo é enviado na linha de comando.
    command = ('set -eu; umask 077; file=$(mktemp /dev/shm/atlas.XXXXXX); '
               'trap \'rm -f "$file"\' EXIT; cat > "$file"; '
               f'n8n import:{kind} --input="$file"')
    run("exec", "-T", "n8n", "sh", "-c", command, input=json.dumps(records).encode())
for workflow in workflows:
    run("exec", "-T", "n8n", "n8n", "publish:workflow", "--id=" + workflow["id"])
run("up", "-d", "--force-recreate", "--no-deps", "--wait", "--wait-timeout", "180", "n8n")

# A rota pode entrar no ar alguns segundos após a prontidão do editor.
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import os

port = os.getenv("ATLAS_TEST_PORT_PREFIX", "") + "5678"
for _ in range(60):
    try:
        with urlopen(Request(f"http://127.0.0.1:{port}/webhook/atlas/requests",
                             data=b"{}", headers={"Content-Type": "application/json"}), timeout=3):
            raise SystemExit("O webhook aceitou acesso sem autenticação")
    except HTTPError as error:
        if error.code in (401, 403):
            break
        if error.code != 404:
            raise
    except URLError:
        pass
    sleep(1)
else:
    raise SystemExit("Webhook não registrado no prazo")