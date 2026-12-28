import json
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import test_intake as intake

prefix = os.getenv("ATLAS_TEST_PORT_PREFIX", "")
erp = f"http://127.0.0.1:{prefix}8000"
mail = f"http://127.0.0.1:{prefix}8025/api/v1/search?query=subject:"


class ApprovalTest(unittest.TestCase):
    submit = intake.IntakeTest.submit
    wait_for = intake.IntakeTest.wait_for
    call = intake.IntakeTest.call
    query = staticmethod(intake.IntakeTest.query)

    def purchase(self, **overrides):
        body = intake.sample | {"external_id": str(uuid4()), "requester": "ana",
                                "department": "LAB", "items": [
                                    {"sku": "KIT", "quantity": 1, "unit_cents": 250000}]} | overrides
        ref = self.submit(body)["request_id"]
        self.wait_for(ref, "PENDING_APPROVAL")
        self.call("/purchase-orders/by-request/" + ref, 404)
        return ref

    def decide(self, ref, choice="APPROVED", key="APPROVER_BRUNO_TOKEN", **changes):
        body = dict(decision=choice, expected_version=3, justification="Revisão fictícia") | changes
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = "Bearer " + intake.env[key]
        req = Request(f"{erp}/approvals/{ref}", json.dumps(body).encode(), headers)
        try:
            with urlopen(req, timeout=12) as response:
                return response.status
        except HTTPError as error:
            return error.code

    def messages(self, ref, *labels):
        expected = sorted(f"Atlas | {label} | {ref}" for label in labels)
        for _ in range(45):
            with urlopen(mail + ref, timeout=5) as response:
                subjects = sorted(m["Subject"] for m in json.load(response)["messages"])
            if len(subjects) >= len(expected):
                break
            time.sleep(1)
        self.assertEqual(subjects, expected)
        self.assertEqual(self.query("purchases",
            f"SELECT count(*) FROM notification_events WHERE request_id='{ref}'"), str(len(labels)))

    def test_authorization_rejection(self):
        ref = self.purchase(requester=" ANA ")
        self.assertEqual(self.decide(ref, key=None), 401)
        self.assertEqual(self.decide(ref, key="ERP_TOKEN"), 401)
        self.assertEqual(self.decide(ref, key="APPROVER_ANA_TOKEN"), 403)
        self.assertEqual(self.decide(ref, actor="bruno"), 422)
        self.assertEqual(self.decide(ref, justification=" "), 422)
        self.assertEqual(self.decide(ref, expected_version=2), 409)
        self.assertEqual(self.decide(ref, "REJECTED"), 200)
        self.assertEqual(self.decide(ref), 409)
        self.wait_for(ref, "REJECTED")
        self.messages(ref, "Revisão solicitada", "Compra rejeitada")
        self.call("/purchase-orders/by-request/" + ref, 404)

    def test_concurrent_approval(self):
        ref = self.purchase()
        with ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(lambda _: self.decide(ref), range(8)))
        self.assertEqual(sorted(codes), [200] + [409]*7)
        state = self.wait_for(ref, "COMPLETED")
        self.assertEqual(state["version"], 6)
        self.assertEqual(self.call("/purchase-orders/by-request/" + ref)["total_cents"], 250000)
        self.assertEqual(self.decide(ref, "REJECTED"), 409)
        self.messages(ref, "Revisão solicitada", "Pedido concluído")
        self.assertEqual(self.query("purchases", f"""
            SELECT actor, decision, version FROM approvals WHERE request_id='{ref}'
        """), "bruno|APPROVED|3")

    def test_blocked(self):
        for options in ({"supplier_id": "S2"}, {"department": "RH"}):
            ref = self.purchase(**options)
            self.assertEqual(self.decide(ref), 409)
            self.assertEqual(self.decide(ref, "REJECTED"), 200)
            self.call("/purchase-orders/by-request/" + ref, 404)

    def test_expiration(self):
        for automatic in (True, False):
            ref = self.purchase()
            self.query("purchases", f"""
                UPDATE approvals SET expires_at=clock_timestamp()-interval '1 second'
                WHERE request_id='{ref}'
            """)
            if not automatic:
                self.assertIn(self.decide(ref), (409, 410))
            self.wait_for(ref, "REJECTED")
            self.assertEqual(self.decide(ref), 409)
            self.messages(ref, "Revisão solicitada", "Prazo expirado")
            self.call("/purchase-orders/by-request/" + ref, 404)
            self.assertEqual(self.query("purchases", f"""
                SELECT error_code FROM execution_events
                WHERE correlation_id='{ref}' AND status='REJECTED'
            """), "EXPIRED")

    def test_automatic_notification(self):
        body = intake.sample | {"department": "LAB", "external_id": str(uuid4())}
        ref = self.submit(body)["request_id"]
        self.wait_for(ref, "COMPLETED")
        self.assertEqual(self.submit(body)["request_id"], ref)
        self.messages(ref, "Pedido concluído")


if __name__ == "__main__":
    unittest.main(verbosity=2)
