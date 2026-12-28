import base64
import os
import time
import unittest
from uuid import uuid4

import test_intake as intake


def purchase(name):
    path = intake.root / "fixtures" / "documents" / name
    content = (base64.b64encode(path.read_bytes()).decode() if path.suffix == ".pdf"
               else path.read_text(encoding="utf8"))
    return intake.sample | {"external_id": str(uuid4()),
                            "document": {"format": path.suffix[1:], "content": content}}


class DocumentTest(unittest.TestCase):
    submit = intake.IntakeTest.submit
    call = intake.IntakeTest.call
    query = staticmethod(intake.IntakeTest.query)

    def verify(self, name, result):
        body = purchase(name)
        ref = self.submit(body)["request_id"]
        deadline = time.monotonic() + 145
        while time.monotonic() < deadline:
            status = self.call("/requests/" + ref)["status"]
            if status in ("COMPLETED", "PENDING_APPROVAL"):
                break
            time.sleep(1)
        self.assertEqual(status, "COMPLETED" if result == "MATCH" else "PENDING_APPROVAL", ref)
        self.assertEqual(self.query("purchases",
            f"SELECT result FROM document_checks WHERE request_id='{ref}'"), result)
        self.call("/purchase-orders/by-request/" + ref, 200 if result == "MATCH" else 404)
        self.assertEqual(self.submit(body)["request_id"], ref)
        self.submit(body | {"document": {"format": "xml", "content": "alterado"}}, 409)
        self.submit(intake.sample | {"external_id": body["external_id"]}, 409)

    def test_untrusted(self):
        for name in ("invalid.xml", "invalid.pdf", "injection.xml", "injection.pdf",
                     "missing.xml", "mismatch.xml", "entity.xml"):
            with self.subTest(name=name):
                self.verify(name, "INVALID_DOCUMENT")

    def test_envelope(self):
        for doc in (None, {"format": "exe", "content": "x"},
                    {"format": "xml", "content": "x" * 65537}):
            self.submit(intake.sample | {"document": doc}, 422)

    @unittest.skipUnless(os.getenv("ATLAS_DOCUMENT_MODE"), "Requer modo de inferência explícito")
    def test_model(self):
        mode = os.environ["ATLAS_DOCUMENT_MODE"]
        self.assertIn(mode, ("MATCH", "UNAVAILABLE"))
        for name in ("valid.xml", "valid.pdf"):
            with self.subTest(name=name):
                self.verify(name, mode)


if __name__ == "__main__":
    unittest.main(verbosity=2)
