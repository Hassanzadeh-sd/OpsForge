"""Executable security-invariant tests.

These turn the documented security rules into assertions a CI run enforces,
following the independent engineering review's request for executable
guarantees instead of documented rules:

- secrets never survive redaction into evidence payloads;
- every generated remediation plan keeps the human approval chain on;
- every infrastructure change carries the external executor flag;
- every typed action declares a risk level and a rollback note;
- the host adapter cannot mark recovery unless the agent's own fresh
  evidence says so, and refuses private endpoint targets by default.
"""
from __future__ import annotations

import asyncio
import os
import unittest
from unittest import mock

import httpx

from backend.app.services.infrastructure_providers import (
    redact_sensitive,
    scan_resources,
)
from agents.remediation_engine import ACTION_CATALOG
from backend.app.adapters.virtual_machine.linux_host import (
    LinuxHostAdapter,
    validate_agent_endpoint,
)


class RedactionInvariants(unittest.TestCase):
    def test_nested_secret_keys_are_masked(self):
        payload = {  # sanitization-allow: redaction fixtures
            "name": "db-1",
            "config": {
                "password": "hunter2",  # sanitization-allow: redaction fixture
                "api_key": "sk-123",  # sanitization-allow: redaction fixture
                "nested": [{"rancher_token": "abc"}],  # sanitization-allow: redaction fixture
                "note": "safe value",
            },
        }
        redacted = redact_sensitive(payload)
        self.assertEqual(redacted["name"], "db-1")
        self.assertEqual(redacted["config"]["password"], "***")
        self.assertEqual(redacted["config"]["api_key"], "***")
        self.assertEqual(redacted["config"]["nested"][0]["rancher_token"], "***")
        self.assertEqual(redacted["config"]["note"], "safe value")
        # the original must not be mutated
        self.assertEqual(payload["config"]["password"], "hunter2")

    def test_inline_credentials_in_strings_are_masked(self):
        masked = redact_sensitive("connecting with password=secret123 and token=abcd")
        self.assertNotIn("secret123", masked)
        self.assertNotIn("=abcd", masked)


class ApprovalChainInvariants(unittest.TestCase):
    def test_every_generated_plan_requires_human_confirmation(self):
        env = {
            "VM_TARGETS_JSON": (
                '[{"id":"host-1","type":"virtual_machine","name":"host-1",'
                '"host":"192.0.2.10","criticality":"high",'
                '"metrics":{"disk_percent":97,"cpu_percent":95,"memory_percent":95}}]'
            ),
        }
        with mock.patch.dict(os.environ, env, clear=False):
            result = asyncio.run(scan_resources("virtual_machine", include_probe=False))
        self.assertGreater(result["finding_count"], 0)
        for finding in result["findings"]:
            plan = finding["ops_plan"]
            self.assertTrue(plan["requires_confirmation"], finding["id"])
            self.assertTrue(plan["requires_high_risk_confirmation"], finding["id"])
            for change in plan["changes"]:
                self.assertTrue(change["requires_external_executor"], finding["id"])
                self.assertIn(change["risk"], {"low", "medium", "high"})
                self.assertTrue(change.get("rollback"), finding["id"])

    def test_every_typed_action_declares_risk_and_rollback(self):
        catalog = ACTION_CATALOG
        self.assertGreater(len(catalog), 0)
        for action_id, action in catalog.items():
            with self.subTest(action=action_id):
                self.assertIn(str(action.get("risk", "")).lower(), {"low", "medium", "high"})
                self.assertTrue(str(action.get("rollback") or "").strip())


class RecoveryProofInvariants(unittest.TestCase):
    def test_adapter_cannot_report_recovery_without_agent_consent(self):
        """recovered=true must cohere with status=completed; a lying payload
        that says recovered=true with status=unknown is rejected."""
        from backend.app.adapters.contracts import VerificationResult

        with self.assertRaises(ValueError):
            VerificationResult(
                resource_id="x",
                recovered=True,
                status="unknown",
                checked_at="2026-12-24T00:00:00+00:00",
            ).validate()

    def test_unknown_criteria_keep_the_incident_open(self):
        payload = {
            "checked_at": "2026-12-24T00:00:00+00:00",
            "recovered": None,
            "status": "unknown",
            "checks": [{"criterion": "unknown_thing", "passed": None, "detail": "not evaluated"}],
        }
        adapter = LinuxHostAdapter(
            endpoint="https://agent.example.internal:9117",
            token="t",
            resource_id="h1",
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)),
        )
        from backend.app.adapters.contracts import InfrastructureResource

        resource = InfrastructureResource(
            id="h1", domain="virtual_machine", name="h1", provider="opsforge-host-agent",
        )
        result = asyncio.run(adapter.verify(resource, {}, ["unknown_thing"]))
        result.validate()
        self.assertIsNone(result.recovered)
        self.assertEqual(result.status, "unknown")

    def test_private_and_loopback_endpoints_refused_by_default(self):
        with mock.patch.dict(os.environ, {"OPSFORGE_ALLOW_PRIVATE_AGENTS": "false"}, clear=False):
            for url in ("http://127.0.0.1:9117", "http://198.51.100.5:9117", "http://203.0.113.7/latest"):
                with self.assertRaises(ValueError, msg=url):
                    validate_agent_endpoint(url)


if __name__ == "__main__":
    unittest.main()
