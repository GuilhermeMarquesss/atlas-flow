import os
import json
import subprocess
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

root = Path(__file__).resolve().parents[2]
env = dict(line.split("=", 1) for line in (root / ".env").read_text().splitlines() if "=" in line)
prefix = "00000000-0000-4000-8000-00000000000"


class ERPTest(unittest.TestCase):
    def call(self, path, code=200, body=None, key=None, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + env["ERP_TOKEN"]
        if key:
            headers["Idempotency-Key"] = key
        data = json.dumps(body).encode() if body else None
        try:
            response = urlopen(Request(f"http://127.0.0.1:{os.getenv('ATLAS_TEST_PORT_PREFIX', '')}8000" + path, data, headers), timeout=15)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.status, code, path)
            return json.load(response)

    def test_access(self):
        self.call("/health", auth=False)
        self.call("/budgets/TI", 401, auth=False)
        self.assertTrue(self.call("/suppliers/S1")["active"])
        self.call("/suppliers/unknown", 404)
        self.call("/purchase-orders", 422, {"request_id": prefix + "1"})
        self.call("/purchase-orders", 422, {"request_id": prefix + "1", "total": 1}, "demo")
        self.call("/purchase-orders", 413, {"x": "a" * 1200}, "demo")

    def test_blocked(self):
        for number in "234":
            ref = prefix + number
            self.call("/purchase-orders", 409, {"request_id": ref}, "demo-" + number)
            self.call("/purchase-orders/by-request/" + ref, 404)
            state = self.call("/requests/" + ref)
            if number == "2":
                self.assertIn((state["status"], state["version"]),
                              (("PENDING_APPROVAL", 1), ("REJECTED", 2)))
            else:
                self.assertEqual(state["version"], 1)
        self.assertEqual(self.call("/budgets/RH")["balance_cents"], 100)

    def test_concurrent(self):
        ref = prefix + "1"
        body = {"request_id": ref}
        with ThreadPoolExecutor(8) as pool:
            orders = list(pool.map(lambda _: self.call("/purchase-orders", 200, body, "demo-1"), range(8)))
        order = self.call("/purchase-orders/by-request/" + ref)
        self.assertEqual(orders, [order] * 8)
        self.assertEqual(order["total_cents"], 50000)
        self.call("/purchase-orders", 409, body, "different")
        self.call("/purchase-orders", 409, {"request_id": prefix + "5"}, "demo-1")
        self.assertEqual(self.call("/budgets/TI")["balance_cents"], 450000)
        state = self.call("/requests/" + ref)
        self.assertEqual((state["status"], state["version"]), ("COMPLETED", 3))
        query = """SELECT (SELECT count(*) FROM purchase_orders WHERE request_id='00000000-0000-4000-8000-000000000001'),
                   string_agg(status::text, ',' ORDER BY created_at) FROM execution_events WHERE correlation_id='00000000-0000-4000-8000-000000000001'"""
        result = subprocess.check_output(
            ["docker", "compose", "exec", "-T", "db", "psql", "-U", "postgres",
             "-d", "purchases", "-Atc", query], cwd=root, text=True)
        self.assertEqual(result.strip(), "1|PROCESSING,COMPLETED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
