from pathlib import Path
from secrets import token_hex

root = Path(__file__).resolve().parents[1]
target = root / ".env"
existing = target.read_text(encoding="utf8") if target.exists() else ""
keys = {line.partition("=")[0] for line in existing.splitlines()}
with target.open("a", encoding="utf8") as output:
    if existing and not existing.endswith("\n"):
        output.write("\n")
    for line in (root / ".env.example").read_text().splitlines():
        if line and line.partition("=")[0] not in keys:
            output.write(line + (token_hex(32) if line.endswith("=") else "") + "\n")
