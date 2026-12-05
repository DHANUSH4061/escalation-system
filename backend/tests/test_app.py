import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import create_app  # noqa: E402


class EscalationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "test.db")
        self.config = {"JWT_SECRET": "t" * 40, "DATABASE_PATH": self.path, "SEVERITY_THRESHOLD": 3,
                       "TIMEOUT_MINUTES": 60, "STAFF_INVITE_CODE": "staff"}
        self.client = create_app(self.config).test_client()
        self.reporter = self.register("r@x.com", "REPORTER")
        self.handler = self.register("h@x.com", "HANDLER")
        self.manager = self.register("m@x.com", "ESCALATION_MANAGER")

    def tearDown(self):
        self.tmp.cleanup()

    def register(self, email, role):
        res = self.client.post("/api/auth/register", json={
            "name": role, "email": email, "password": "password123", "role": role, "invite_code": "staff"})
        self.assertEqual(res.status_code, 201, res.json)
        return {"Authorization": f"Bearer {res.json['token']}"}

    def raise_issue(self, severity):
        res = self.client.post("/api/issues", headers=self.reporter,
                               json={"title": "T", "description": "D", "severity": severity})
        self.assertEqual(res.status_code, 201, res.json)
        return res.json["issue"]

    def set_status(self, issue, status, who=None):
        return self.client.patch(f"/api/issues/{issue['id']}/status",
                                 headers=who or self.handler, json={"status": status})

    def resolve(self, issue, who=None):
        return self.client.patch(f"/api/issues/{issue['id']}/resolve", headers=who or self.manager)

    def age(self, issue, minutes):
        db = sqlite3.connect(self.path)
        with db:
            db.execute("UPDATE issues SET created_at = datetime('now', ?) WHERE id = ?",
                       (f"-{minutes} minutes", issue["id"]))
        db.close()

    def listed(self, who):
        return self.client.get("/api/issues", headers=who).json["issues"]

    def test_severity_must_exceed_threshold(self):
        self.assertFalse(self.raise_issue(3)["is_escalated"])
        high = self.raise_issue(4)
        self.assertEqual((high["is_escalated"], high["escalation_reason"]), (True, "SEVERITY"))

    def test_timeout_escalates_and_blocks_handler(self):
        issue = self.raise_issue(1)
        self.age(issue, 59)
        self.assertFalse(self.listed(self.manager))
        self.age(issue, 61)
        # The handler's very first request after the deadline is already blocked.
        self.assertEqual(self.set_status(issue, "RESOLVED").status_code, 403)
        self.assertEqual(self.listed(self.manager)[0]["escalation_reason"], "TIMEOUT")

    def test_only_manager_resolves_escalated(self):
        issue = self.raise_issue(5)
        self.assertEqual(self.set_status(issue, "IN_PROGRESS").status_code, 403)
        self.assertEqual(self.resolve(issue, self.handler).status_code, 403)
        self.assertEqual(self.resolve(issue, self.reporter).status_code, 403)
        done = self.resolve(issue)
        self.assertEqual(done.json["issue"]["status"], "RESOLVED")
        self.assertEqual(self.resolve(issue).status_code, 409)

    def test_handler_flow_and_resolved_never_escalates(self):
        issue = self.raise_issue(2)
        self.assertEqual(self.resolve(issue).status_code, 404)  # not escalated
        self.assertEqual(self.set_status(issue, "IN_PROGRESS").status_code, 200)
        self.assertEqual(self.set_status(issue, "OPEN").status_code, 409)
        self.assertEqual(self.set_status(issue, "RESOLVED").status_code, 200)
        self.age(issue, 500)
        self.assertFalse(self.listed(self.reporter)[0]["is_escalated"])

    def test_ownership(self):
        issue = self.raise_issue(1)
        other_handler = self.register("h2@x.com", "HANDLER")
        other_reporter = self.register("r2@x.com", "REPORTER")
        self.assertEqual(self.set_status(issue, "RESOLVED", other_handler).status_code, 404)
        self.assertEqual(self.listed(other_reporter), [])
        res = self.client.get(f"/api/issues/{issue['id']}", headers=other_reporter)
        self.assertEqual(res.status_code, 404)

    def test_auth_and_validation(self):
        self.assertEqual(self.client.get("/api/issues").status_code, 401)
        bad = {"Authorization": "Bearer nonsense"}
        self.assertEqual(self.client.get("/api/issues", headers=bad).status_code, 401)
        for severity in (0, 6, "5", True, None):
            res = self.client.post("/api/issues", headers=self.reporter,
                                   json={"title": "T", "description": "D", "severity": severity})
            self.assertEqual(res.status_code, 400, severity)
        res = self.client.post("/api/auth/register", json={
            "name": "x", "email": "z@x.com", "password": "password123", "role": "ESCALATION_MANAGER"})
        self.assertEqual(res.status_code, 403)
        res = self.client.post("/api/auth/login", json={"email": "r@x.com", "password": "wrong-pass"})
        self.assertEqual(res.status_code, 401)

    def test_state_persists_across_restart(self):
        self.raise_issue(5)
        self.client = create_app(self.config).test_client()
        self.assertTrue(self.listed(self.manager)[0]["is_escalated"])


if __name__ == "__main__":
    unittest.main()
