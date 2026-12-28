"""Casos negativos do contrato dos exports. Nenhum segredo real é utilizado."""
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from validate_exports import FILES, ROOT, verify


class ExportTest(TestCase):
    def test_reject_invalid_exports(self):
        for change in ("duplicate", "credential", "orphan", "subflow", "inline", "active", "error"):
            with self.subTest(change=change), TemporaryDirectory() as tmp:
                folder = copytree(ROOT / "workflows", Path(tmp) / "workflows")
                path = folder / FILES[0]
                data = json.loads(path.read_text(encoding="utf8"))
                nodes = data["nodes"]
                if change == "credential":
                    nodes[0]["credentials"]["httpHeaderAuth"]["value"] = "ficticio"
                elif change == "orphan":
                    data["connections"].clear()
                elif change == "subflow":
                    target = next(n for n in nodes if n["type"].endswith(".executeWorkflow"))
                    target["parameters"]["workflowId"]["value"] = "missing"
                elif change == "inline":
                    nodes[0]["parameters"]["password"] = "ficticio"
                elif change == "error":
                    del data["settings"]["errorWorkflow"]
                elif change == "active":
                    data["active"] = True
                raw = json.dumps(data)
                if change == "duplicate":
                    raw = '{"active": false,' + raw[1:]
                path.write_text(raw, encoding="utf8")
                with self.assertRaises(ValueError):
                    verify(folder)


if __name__ == "__main__":
    main()
