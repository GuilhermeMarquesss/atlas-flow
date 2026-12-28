import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
import subprocess
from unittest import main, TestCase
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import test_erp
from test_erp import env

root = Path(__file__).resolve().parents[2]
sample = json.loads((root / "fixtures/requests/low-risk.json").read_text(encoding="utf8"))


class IntakeTest(TestCase):
    call = test_erp.ERPTest.call

    def submit(self, body, code=202, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["X-Atlas-Key"] = env["WEBHOOK_TOKEN"]
        request = Request(f"http://127.0.0.1:{os.getenv('ATLAS_TEST_PORT_PREFIX', '')}5678/webhook/atlas/requests",
                                   json.dumps(body).encode(), headers)
        try:
            response = urlopen(request, timeout=30)
        except HTTPError as error:
            response = error
        with response:
            self.assertIn(response.status, (401, 403) if not auth else (code,))
            if auth:
                return json.load(response)

    def wait_for(self, ref, status):
        for _ in range(60):
            state = self.call("/requests/" + ref)
            if state["status"] == status:
                return state
            time.sleep(0.5)
        self.fail(f"{ref} ficou em {state['status']}")

    def test_invalid(self):
        self.submit(sample, auth=False)
        for change in ({"currency": "USD"}, {"items": []}, {"department": "missing"},
                       {"total": 1}, {"items": sample["items"] * 2},
                       {"items": [{"sku": "A", "quantity": 1, "unit_cents": 0.5}]},
                       {"requester": None}, {"supplier_id": "../budgets"}):
            self.assertEqual(self.submit(sample | change, 422)["status"], "INVALID")

    def test_review(self):
        for change in ({"supplier_id": "S2"}, {"department": "RH"},
                       {"items": [{"sku": "A", "quantity": 1, "unit_cents": 250000}]}):
            key = str(uuid4())
            data = sample | change | {"external_id": "ATLAS-REVIEW-" + key}
            ref = self.submit(data)["request_id"]
            self.assertEqual(self.wait_for(ref, "PENDING_APPROVAL")["version"], 3)
            self.call("/purchase-orders/by-request/" + ref, 404)

    def test_threshold(self):
        data = sample | {"external_id": "ATLAS-BOUNDARY", "items": [
            {"sku": "A", "quantity": 2, "unit_cents": 30000},
            {"sku": "B", "quantity": 1, "unit_cents": 40000}]}
        ref = self.submit(data)["request_id"]
        self.wait_for(ref, "COMPLETED")
        self.assertEqual(self.call("/purchase-orders/by-request/" + ref)["total_cents"], 100000)

    def test_concurrent(self):

        body = sample | {"external_id": "ATLAS-RACE", "requester": "Ana, da Silva"}
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda _: self.submit(body), range(8)))
        ref = results[0]["request_id"]
        self.assertEqual({r["request_id"] for r in results}, {ref})
        self.assertEqual(self.wait_for(ref, "COMPLETED")["version"], 5)
        self.assertEqual(self.call("/purchase-orders/by-request/" + ref)["total_cents"], 50000)
        self.assertEqual(self.submit(body)["status"], "COMPLETED")
        self.assertEqual(self.submit(body | {"requester": "Outra pessoa"}, 409)["status"], "CONFLICT")
        query = """
            SELECT count(*), string_agg(e.status::text, ',' ORDER BY e.created_at)
            FROM execution_events e JOIN purchase_requests r ON r.id=e.correlation_id
            JOIN purchase_orders o ON o.request_id=r.id
            WHERE r.source='webhook' AND r.external_id='ATLAS-RACE'
        """
        self.assertEqual(self.query("purchases", query),
                         "5|RECEIVED,VALIDATING,APPROVED,PROCESSING,COMPLETED")
        expected = self.query("purchases", """
            SELECT 1000000-coalesce(sum(total_cents),0)
            FROM purchase_orders o JOIN purchase_requests r ON r.id=o.request_id
            WHERE r.department='OPS'
        """)
        self.assertEqual(self.call("/budgets/OPS")["balance_cents"], int(expected))

    @staticmethod
    def query(database, statement):
        return subprocess.check_output(
            ["docker", "compose", "exec", "-T", "db", "psql", "-U", "postgres",
             "-d", database, "-Atc", statement], cwd=root, text=True).strip()

    def test_header_hidden(self):
        self.submit(sample | {"currency": "USD"}, 422)
        # Nunca imprimir os dados de execução, mesmo em caso de falha.
        latest = self.query("n8n", 'SELECT data FROM execution_data ORDER BY "executionId" DESC LIMIT 1')
        self.assertFalse(env["WEBHOOK_TOKEN"] in latest, "Cabeçalho persistido na execução")


if __name__ == "__main__":
    main(verbosity=2)
