"""Usa as autoridades certificadoras do Windows em um processo temporário do Ollama."""
import ssl
import subprocess

bundle = "".join(ssl.DER_cert_to_PEM_cert(cert)
                 for cert in ssl.create_default_context().get_ca_certs(binary_form=True))
command = """
set -eu
cert=$(mktemp)
cat > "$cert"
export SSL_CERT_FILE="$cert" OLLAMA_HOST=127.0.0.1:11436
ollama serve >/dev/null 2>&1 &
pid=$!
trap 'kill "$pid"; rm -f "$cert"' EXIT
sleep 3
ollama pull "$OLLAMA_MODEL"
"""
subprocess.run(["docker", "compose", "exec", "-T", "ollama", "sh", "-c", command],
               input=bundle.encode(), check=True)
