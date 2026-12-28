from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copytree, copy2
from uuid import uuid4
import subprocess as sp
import sys
import os

root = Path(__file__).resolve().parents[2]
project = "atlas-check-" + uuid4().hex[:12]
with TemporaryDirectory(prefix=project) as folder:
    target = Path(folder)
    for path in ["scripts", "workflows", "database", "fixtures", "erp-mock", "tests/integration"]:
        copytree(root / path, target / path)
    copy2(root / ".env.example", target)
    # Só a cópia temporária do ERP recebe a simulação de perda de resposta.
    app = target / "erp-mock/app"
    copy2(target / "tests/integration/faults.py", app)
    with (app / "main.py").open("a", encoding="utf8") as output:
        output.write("\nfrom .faults import install_faults\ninstall_faults(app, connect)\n")
    compose = (root / "compose.yaml").read_text(encoding="utf8")
    for port in ("8000", "5678", "8025"):
        compose = compose.replace(f"127.0.0.1:{port}:", f"127.0.0.1:1{port}:")
    (target / "compose.yaml").write_text(compose, encoding="utf8")
    env = os.environ.copy()
    env["COMPOSE_PROJECT_NAME"] = project
    env["COMPOSE_FILE"] = str(target / "compose.yaml")
    env["ATLAS_DOCUMENT_MODE"] = "UNAVAILABLE"
    env["ATLAS_TEST_PORT_PREFIX"] = "1"

    def run(*args):
        sp.run(args, cwd=target, env=env, check=True)

    run(sys.executable, "scripts/setup.py")
    try:
        run("docker", "compose", "up", "-d", "--build", "--wait", "--wait-timeout", "240",
            "n8n", "erp", "mailpit")
        run(sys.executable, "scripts/import_workflows.py")
        run(sys.executable, "-m", "unittest", "discover", "-s", "tests/integration", "-v")
    finally:
        run("docker", "compose", "-p", project, "down", "--volumes", "--rmi", "local")
