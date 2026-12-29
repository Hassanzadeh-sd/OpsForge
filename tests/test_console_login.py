"""Console login and session token tests.

Covers the /api/login endpoint and the Bearer session token path added for
the console login screen: wrong password rejected, correct credentials
issue an admin token, gated APIs reject missing tokens and accept valid
Bearer tokens.
"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ENV = {  # sanitization-allow: unit-test fixture credentials
    "CONSOLE_AUTH_REQUIRED": "true",
    "CONSOLE_BASIC_AUTH_USERNAME": "admin",
    "CONSOLE_BASIC_AUTH_PASSWORD": "s3cret",
    "CONSOLE_ADMIN_MODE": "true",
    "CONSOLE_ADMIN_USERS": "admin",
    "CONSOLE_SESSION_SECRET": "unit-test-secret",
}


class ConsoleLoginTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        import backend.app.application as app_module

        self._old_env = {key: os.environ.get(key) for key in ENV}
        os.environ.update(ENV)
        self.addCleanup(self._restore_env)
        self.client = TestClient(app_module.app)

    def _restore_env(self):
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_login_rejects_wrong_password(self):  # sanitization-allow: test fixture
        response = self.client.post("/api/login", json={"username": "admin", "password": "nope"})  # sanitization-allow: test fixture
        self.assertEqual(response.status_code, 401)

    def test_login_issues_admin_token_that_gates_and_grants(self):  # sanitization-allow: test fixture
        issued = self.client.post("/api/login", json={"username": "admin", "password": "s3cret"})  # sanitization-allow: test fixture
        self.assertEqual(issued.status_code, 200)
        token = issued.json()["token"]
        self.assertEqual(issued.json()["role"], "admin")

        denied = self.client.get("/api/session")
        self.assertEqual(denied.status_code, 401)

        granted = self.client.get("/api/session", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(granted.status_code, 200)
        self.assertEqual(granted.json()["role"], "admin")

    def test_garbage_token_is_rejected(self):
        response = self.client.get(
            "/api/session", headers={"Authorization": "Bearer admin.9999999999.deadbeef"}  # sanitization-allow: garbage fixture
        )
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
