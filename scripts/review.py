"""Cliente de demonstração local. As identidades são fictícias."""
import argparse
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID

parser = argparse.ArgumentParser(description="Registrar decisão no ERP local")
parser.add_argument("usuario", choices=["ana", "bruno"])
parser.add_argument("solicitacao", type=UUID)
parser.add_argument("versao", type=int)
parser.add_argument("decisao", choices=["aprovar", "rejeitar"])
parser.add_argument("justificativa")
args = parser.parse_args()
env_file = Path(__file__).resolve().parents[1] / ".env"
env = dict(line.split("=", 1) for line in env_file.read_text().splitlines() if "=" in line)
payload = {
    "decision": "APPROVED" if args.decisao == "aprovar" else "REJECTED",
    "expected_version": args.versao,
    "justification": args.justificativa,
}
request = Request(f"http://127.0.0.1:8000/approvals/{args.solicitacao}",
                  json.dumps(payload).encode(), {
                      "Content-Type": "application/json",
                      "Authorization": "Bearer " + env[f"APPROVER_{args.usuario.upper()}_TOKEN"],
                  })
try:
    with urlopen(request, timeout=10) as response:
        result = json.load(response)
        print(f"Decisão registrada. Estado {result['status']}, versão {result['version']}.")
except HTTPError as error:
    detail = json.load(error).get("detail")
    if not isinstance(detail, str):
        detail = "Confira a versão e a justificativa."
    raise SystemExit(f"HTTP {error.code} — {detail}") from None
