"""Verifica contratos estruturais antes da importação real pelo n8n."""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("ingestion", "document-processing", "purchase-validation", "human-approval",
         "erp-integration", "notifications", "error-handler", "recovery")
FILES = [f"{i:02d}-{name}.json" for i, name in enumerate(NAMES, 1)]
CREDENTIALS = {
    "postgres": {"atlasDbAccess002": "Atlas Compras"},
    "smtp": {"atlasMailAuth006": "Atlas Mailpit"},
    "httpHeaderAuth": {"atlasErpAuth0002": "Atlas ERP", "atlasHookAuth002": "Atlas Entrada"},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "Chave JSON repetida")
    return result


def verify(folder):
    require(sorted(p.name for p in folder.glob("*.json")) == FILES, "Conjunto de exports incorreto")
    flows = []
    for name in FILES:
        raw = (folder / name).read_text(encoding="utf8")
        require(not re.search(r'(?i)"(password|authorization|token|apiKey|secret|accessToken|privateKey)"\s*:'
                              r'|bearer\s+\S+|[a-f0-9]{64}|\$env\b', raw),
                f"{name} contém possível segredo ou acesso ao ambiente")
        flows.append(json.loads(raw, object_pairs_hook=unique,
                                parse_constant=lambda _: require(False, "Número JSON inválido")))
    ids = [flow["id"] for flow in flows]
    require(len(set(ids)) == len(FILES), "IDs de fluxo repetidos")
    for index, flow in enumerate(flows):
        name = FILES[index]
        require(flow["active"] is False and not flow.get("pinData") and not flow.get("staticData"),
                f"{name} contém dados locais ou está ativo")
        require(flow["settings"].get("errorWorkflow") == (None if index == 6 else ids[6]),
                f"{name} possui fluxo de erro incorreto")
        nodes = flow["nodes"]
        names = {n["name"] for n in nodes}
        require(len(names) == len(nodes) == len({n["id"] for n in nodes}) > 0, f"{name} tem nós inválidos")
        edges = flow["connections"]
        require(set(edges) <= names, f"{name} tem origem inexistente")
        seen, pending = set(), [nodes[0]["name"]]
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            for branch in edges.get(current, {}).get("main", []):
                pending.extend(link["node"] for link in branch)
        require(seen == names, f"{name} tem destino inválido ou nó desconectado")
        for node in nodes:
            require(node["type"].startswith("n8n-nodes-base.") and node["typeVersion"] > 0,
                    f"{name} tem nó não reconhecido")
            for kind, ref in node.get("credentials", {}).items():
                require(set(ref) == {"id", "name"} and
                        CREDENTIALS.get(kind, {}).get(ref["id"]) == ref["name"],
                        f"{name} possui credencial fora do contrato")
            if node["type"].endswith(".executeWorkflow"):
                target = node["parameters"]["workflowId"]["value"]
                require(target in ids and target != flow["id"], f"{name} chama fluxo inválido")
            if node["type"].endswith(".httpRequest"):
                require(node["parameters"]["url"].lstrip("=").startswith(
                    ("http://erp:8000/", "http://ollama:11434/", "http://mailpit:8025/")),
                    f"{name} contém destino HTTP não local")
    print(f"{len(flows)} fluxos e {sum(len(f['nodes']) for f in flows)} nós validados.")


def check_files():
    files = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others",
                                     "--exclude-standard"], cwd=ROOT).decode().split("\0")
    for name in filter(None, files):
        path = ROOT / name
        require(not (path.name.startswith(".env") and name != ".env.example")
                and not name.startswith((".demo/", ".capture/", "erp-mock/wheels/"))
                and path.suffix.lower() not in {".pem", ".key", ".pfx", ".p12"},
                f"Arquivo privado ou local no conjunto de publicação: {name}")
        if path.is_file() and path.suffix.lower() not in {".pdf", ".png", ".jpg"}:
            require(not re.search(rb"(?im)^[A-Z_]*(?:TOKEN|PASSWORD|SECRET|ENCRYPTION_KEY)=\S+"
                                  rb"|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
                                  rb"|gh[pousr]_[A-Za-z0-9]{36,}", path.read_bytes()),
                    f"Possível segredo em {name}")


if __name__ == "__main__":
    check_files()
    verify(ROOT / "workflows")
