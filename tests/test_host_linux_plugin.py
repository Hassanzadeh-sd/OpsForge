"""Contract tests for the OpsForge host-linux plugin.

Covers the in-process adapter contract, endpoint validation, the skill
packages, the action catalog and the host agent's own safety rails.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import httpx
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = REPO_ROOT / "plugins" / "host-linux"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.adapters import ADAPTER_REGISTRY  # noqa: E402
from backend.app.adapters.virtual_machine.linux_host import (  # noqa: E402
    LinuxHostAdapter,
    adapters_from_env,
    register_host_adapters_from_env,
    validate_agent_endpoint,
)
from backend.app.services.agent_skill_packages import read_package  # noqa: E402

PUBLIC_URL = "https://host-agent.example.internal:9117"


def _agent_transport(handler) -> httpx.AsyncBaseTransport:
    return httpx.MockTransport(handler)


class EndpointValidationTests(unittest.TestCase):
    def test_rejects_non_http_schemes(self):
        for url in ("ftp://host.internal", "file:///etc/passwd", "unix:/tmp/sock"):
            with self.assertRaises(ValueError):
                validate_agent_endpoint(url)

    def test_rejects_embedded_credentials(self):  # sanitization-allow: URL fixture
        with self.assertRaises(ValueError):
            validate_agent_endpoint("https://user:pass@host-agent.example.internal:9117")  # sanitization-allow: URL fixture

    def test_blocks_private_addresses_by_default(self):
        with mock.patch.dict(os.environ, {"OPSFORGE_ALLOW_PRIVATE_AGENTS": "false"}):
            with self.assertRaises(ValueError):
                validate_agent_endpoint("http://127.0.0.1:9117")
            with self.assertRaises(ValueError):
                validate_agent_endpoint("http://192.0.2.10:9117")
            with self.assertRaises(ValueError):
                validate_agent_endpoint("http://198.51.100.254/latest/meta-data")

    def test_allows_private_addresses_when_opted_in(self):
        with mock.patch.dict(os.environ, {"OPSFORGE_ALLOW_PRIVATE_AGENTS": "true"}):
            validated = validate_agent_endpoint("http://198.51.100.10:9117")
        self.assertEqual(validated, "http://198.51.100.10:9117")

    def test_public_endpoint_allowed_without_opt_in(self):
        self.assertEqual(validate_agent_endpoint(PUBLIC_URL), PUBLIC_URL)


class AdapterContractTests(unittest.TestCase):
    def _adapter(self, handler, **overrides) -> LinuxHostAdapter:
        defaults = dict(
            endpoint=PUBLIC_URL,
            token="test-token",
            resource_id="db-host-1",
            display_name="Database host 1",
            timeout_seconds=5,
            transport=_agent_transport(handler),
        )
        defaults.update(overrides)
        return LinuxHostAdapter(**defaults)

    def test_descriptor_is_valid_and_read_only(self):
        adapter = self._adapter(lambda request: httpx.Response(200, json={"resources": []}))
        descriptor = adapter.descriptor
        descriptor.validate()
        self.assertEqual(descriptor.domain, "virtual_machine")
        self.assertTrue(descriptor.read_only)
        self.assertEqual(descriptor.provider, "opsforge-host-agent")

    def test_discover_maps_to_resource_contract(self):
        payload = {
            "resources": [{
                "id": "db-host-1",
                "name": "Database host 1",
                "environment": "prod",
                "labels": {"role": "db"},
                "facts": {"agent_version": "1.0.0"},
            }],
        }

        async def scenario():
            adapter = self._adapter(lambda request: httpx.Response(200, json=payload))
            resources = await adapter.discover({"account_ref": "ops"})
            return resources

        import asyncio
        resources = asyncio.run(scenario())
        self.assertEqual(len(resources), 1)
        resource = resources[0]
        resource.validate()  # raises on contract violations
        self.assertEqual(resource.domain, "virtual_machine")
        self.assertEqual(resource.subtype, "linux")
        self.assertEqual(resource.endpoint_ref, PUBLIC_URL)
        self.assertEqual(resource.labels["role"], "db")

    def test_collect_evidence_returns_evidence_contract(self):
        payload = {
            "observed_at": "2026-12-24T12:00:00+00:00",
            "health": "degraded",
            "signals": [{"name": "disk_capacity", "state": "degraded", "detail": "88%"}],
            "metrics": {"disk": {"disk_max_usage_percent": 88}},
            "errors": [{"type": "zfs", "error": "zpool not installed on this host"}],
        }

        async def scenario():
            adapter = self._adapter(lambda request: httpx.Response(200, json=payload))
            from backend.app.adapters.contracts import InfrastructureResource
            resource = InfrastructureResource(
                id="db-host-1", domain="virtual_machine", name="db-host-1", provider="opsforge-host-agent",
            )
            return await adapter.collect_evidence(resource, {"evidence_types": ["disk", "zfs"]})

        import asyncio
        bundle = asyncio.run(scenario())
        bundle.validate()
        self.assertEqual(bundle.domain, "virtual_machine")
        self.assertEqual(bundle.health, "degraded")
        self.assertEqual(bundle.collection_errors[0]["type"], "zfs")
        public = bundle.public()
        self.assertIn("metrics", public)

    def test_verify_maps_unknown_criteria_to_unknown_status(self):
        payload = {
            "checked_at": "2026-12-24T12:00:00+00:00",
            "recovered": None,
            "status": "unknown",
            "checks": [{"criterion": "made_up_criterion", "passed": None, "detail": "not evaluated"}],
        }

        async def scenario():
            adapter = self._adapter(lambda request: httpx.Response(200, json=payload))
            from backend.app.adapters.contracts import InfrastructureResource
            resource = InfrastructureResource(
                id="db-host-1", domain="virtual_machine", name="db-host-1", provider="opsforge-host-agent",
            )
            return await adapter.verify(resource, {}, ["made_up_criterion"])

        import asyncio
        result = asyncio.run(scenario())
        result.validate()
        self.assertIsNone(result.recovered)
        self.assertEqual(result.status, "unknown")

    def test_fail_closed_when_agent_errors(self):
        async def scenario():
            adapter = self._adapter(lambda request: httpx.Response(503, json={"detail": "down"}))
            return await adapter.discover({})

        import asyncio
        with self.assertRaises(RuntimeError):
            asyncio.run(scenario())

    def test_registration_from_env_is_idempotent(self):
        env = {
            "HOST_AGENTS_JSON": (
                '[{"id": "test-db-host", "url": "https://host-agent.example.internal:9117", '
                '"token_env": "HOST_AGENT_TOKEN_TEST", "name": "Test DB host"}]'
            ),
            "HOST_AGENT_TOKEN_TEST": "secret-token-value",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            first = register_host_adapters_from_env()
            second = register_host_adapters_from_env()
        self.assertEqual(first, second)
        self.assertIn(first[0], {item["id"] for item in ADAPTER_REGISTRY.list()})
        ADAPTER_REGISTRY.unregister(first[0])

        built = adapters_from_env(env)
        self.assertEqual(len(built), 1)
        self.assertEqual(built[0].token, "secret-token-value")


class SkillPackageTests(unittest.TestCase):
    def _action_catalog_ids(self) -> set[str]:
        catalog = yaml.safe_load((PLUGIN_DIR / "action-catalog.yaml").read_text(encoding="utf-8"))
        self.assertEqual(catalog["apiVersion"], "opsforge.io/v1alpha1")
        self.assertEqual(catalog["kind"], "DomainActionCatalog")
        return {action["id"] for action in catalog["spec"]["actions"]}

    def test_all_skill_packages_parse_and_reference_catalog_actions(self):
        catalog_ids = self._action_catalog_ids()
        skill_dirs = sorted((PLUGIN_DIR / "skills").iterdir())
        self.assertGreaterEqual(len(skill_dirs), 5)
        for package in skill_dirs:
            with self.subTest(skill=package.name):
                record = read_package(package)
                self.assertEqual(record["id"], package.name)
                self.assertTrue(record["symptoms"], f"{package.name} needs symptoms")
                self.assertTrue(record["evidence_required"], f"{package.name} needs evidence")
                self.assertTrue(record["diagnostic_steps"], f"{package.name} needs steps")
                self.assertTrue(record["success_criteria"], f"{package.name} needs criteria")
                self.assertIn(record["risk"], {"low", "medium", "high"})
                unknown = set(record["allowed_actions"]) - catalog_ids
                self.assertFalse(unknown, f"{package.name} references actions outside the catalog: {unknown}")
                self.assertFalse(record["script_policy"].get("enabled"), "skills must not enable bundled scripts")

    def test_manifest_declares_read_only_remote_runtime(self):
        manifest = yaml.safe_load((PLUGIN_DIR / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual(manifest["kind"], "HarnessPlugin")
        spec = manifest["spec"]
        self.assertIn("virtual_machine", spec["domains"])
        self.assertTrue(spec["security"]["read_only"])
        for operation in spec["runtime"]["operations"]:
            self.assertTrue(operation["read_only"], f"{operation['id']} must stay read_only")


class HostAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(PLUGIN_DIR / "provider"))
        import host_agent  # noqa: PLC0415
        cls.agent = host_agent

    @classmethod
    def tearDownClass(cls):
        sys.path.pop(sys.path.index(str(PLUGIN_DIR / "provider")))

    def test_parameter_validators_reject_injection_shapes(self):
        with self.assertRaises(ValueError):
            self.agent.validate_unit_name("nginx; rm -rf /")
        with self.assertRaises(ValueError):
            self.agent.validate_device_path("/dev/sda1 extra")
        with self.assertRaises(ValueError):
            self.agent.validate_journal_window("2h; shutdown")
        self.assertEqual(self.agent.validate_unit_name("nginx.service"), "nginx.service")
        self.assertEqual(self.agent.validate_device_path("/dev/sda"), "/dev/sda")
        self.assertEqual(self.agent.validate_journal_window("-2h"), "-2h")

    def test_collectors_run_from_fixed_whitelist_without_shell(self):
        source = (PLUGIN_DIR / "provider" / "host_agent.py").read_text(encoding="utf-8")
        self.assertNotIn("shell=True", source)
        evidence = self.agent.collect_evidence(["cpu", "memory", "disk"])
        self.assertIn(evidence["health"], {"healthy", "degraded", "critical", "unknown"})
        self.assertTrue(evidence["metrics"], "expected at least one collector to return metrics")
        for signal in evidence["signals"]:
            self.assertIn(signal["state"], {"ok", "degraded", "critical", "unknown"})

    def test_auth_fails_closed_without_token(self):
        from fastapi.testclient import TestClient  # noqa: PLC0415

        app = self.agent.create_app()
        client = TestClient(app)
        with mock.patch.dict(os.environ, {"HOST_AGENT_TOKEN": "", "HOST_AGENT_INSECURE_LOCAL": "false"}, clear=False):
            response = client.post("/discover", json={})
        self.assertEqual(response.status_code, 503)
        with mock.patch.dict(os.environ, {"HOST_AGENT_TOKEN": "t0ken", "HOST_AGENT_INSECURE_LOCAL": "false"}, clear=False):
            missing = client.post("/discover", json={})
            denied = client.post("/discover", json={}, headers={"Authorization": "Bearer wrong"})
            allowed = client.post("/discover", json={}, headers={"Authorization": "Bearer t0ken"})
        self.assertEqual(missing.status_code, 401)
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(allowed.status_code, 200)
        payload = allowed.json()
        self.assertTrue(payload["resources"])
        self.assertEqual(payload["resources"][0]["domain"], "virtual_machine")


if __name__ == "__main__":
    unittest.main()
