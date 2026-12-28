"""Testes com interrupção de serviços somente no projeto descartável do clean_install."""
import os
import subprocess
import time
import unittest
from uuid import uuid4

import test_intake as intake


@unittest.skipUnless(os.getenv("COMPOSE_PROJECT_NAME", "").startswith("atlas-check-")
                     and os.getenv("ATLAS_TEST_PORT_PREFIX") == "1", "Somente em instalação isolada")
class RecoveryTest(unittest.TestCase):
    submit = intake.IntakeTest.submit
    query = staticmethod(intake.IntakeTest.query)
    call = intake.IntakeTest.call
    wait_for = intake.IntakeTest.wait_for

    def purchase(self, tag):
        body = intake.sample | {"department": "LAB", "external_id": f"FAULT-{tag}-{uuid4()}"}
        return self.submit(body)["request_id"]

    def wait_job(self, ref, operation, state, timeout=110):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = self.query("purchases", f"""
                SELECT state, attempts FROM retry_jobs WHERE request_id='{ref}' AND operation='{operation}'
            """)
            if status.startswith(state + "|"):
                return int(status.split("|")[1])
            time.sleep(2)
        self.fail(f"{ref} {operation} aguardava {state}, último estado {status}")

    def test_after_commit(self):
        before = self.call("/budgets/LAB")["balance_cents"]
        ref = self.purchase("TIMEOUT")
        self.wait_for(ref, "COMPLETED")
        self.assertEqual(self.wait_job(ref, "ORDER", "DONE"), 2)
        self.assertEqual(self.query("purchases", f"""
            SELECT string_agg(outcome,',' ORDER BY attempt)
            FROM retry_history h JOIN retry_jobs j ON j.id=h.job_id
            WHERE j.request_id='{ref}' AND operation='ORDER'
        """), "NETWORK,FOUND")
        self.assertEqual(self.call("/budgets/LAB")["balance_cents"], before - 50000)
        self.assertEqual(self.query("purchases", f"""
            SELECT count(*) FROM notification_events WHERE request_id='{ref}' AND kind='COMPLETED'
        """), "1")

    def test_definitive(self):
        ref = self.purchase("CONFLICT")
        self.assertEqual(self.wait_job(ref, "ORDER", "REVIEW"), 1)
        self.assertEqual(self.query("purchases", f"""
            SELECT error_code FROM recovery_review WHERE request_id='{ref}'
        """), "HTTP_409")
        self.call("/purchase-orders/by-request/" + ref, 404)

    def test_mail_reconciliation(self):
        ref = self.purchase("MAIL")
        self.wait_for(ref, "COMPLETED")
        for _ in range(30):
            found = self.query("purchases", f"""
                SELECT count(*) FROM notification_events WHERE request_id='{ref}' AND sent_at IS NOT NULL
            """)
            if found == "1":
                break
            time.sleep(1)
        self.assertEqual(found, "1")
        self.query("purchases", f"""
            UPDATE notification_events SET sent_at=NULL,claimed_at=now()-interval '2 minutes'
            WHERE request_id='{ref}'
        """)
        self.assertEqual(self.wait_job(ref, "MAIL", "DONE"), 1)
        self.assertEqual(self.query("purchases", f"""
            SELECT count(*) FROM notification_events WHERE request_id='{ref}' AND sent_at IS NOT NULL
        """), "1")

    def test_network_restart_and_requeue(self):
        def compose(*args):
            subprocess.run(["docker", "compose", *args], cwd=intake.root, check=True)

        try:
            compose("stop", "erp")
            ref = self.purchase("OFFLINE")
            self.assertEqual(self.wait_job(ref, "CHECK", "REVIEW", 170), 3)
            compose("restart", "n8n")
        finally:
            compose("up", "-d", "--no-deps", "--wait", "--wait-timeout", "240", "erp", "n8n")
        self.assertEqual(self.query("purchases", f"""
            SELECT count(*) FROM recovery_review WHERE request_id='{ref}'
        """), "1")
        self.assertEqual(self.query("purchases", f"""
            SELECT requeue_review(id,'TEST-RESTART') FROM recovery_review WHERE request_id='{ref}'
        """), "t")
        self.wait_job(ref, "ORDER", "DONE")
        self.wait_for(ref, "COMPLETED")
        self.assertEqual(self.query("purchases", f"""
            SELECT count(*) FROM purchase_orders WHERE request_id='{ref}'
        """), "1")
