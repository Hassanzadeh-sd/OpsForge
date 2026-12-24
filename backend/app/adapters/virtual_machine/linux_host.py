"""Read-only Linux host adapter for the OpsForge host agent.

This is the first in-process infrastructure adapter shipped with OpsForge. It
talks to the read-only host agent from ``plugins/host-linux`` over HTTPS or
HTTP and turns its answers into the standard v1 Resource, Evidence and
Verification contracts. The adapter never runs commands on hosts itself and
never executes mutations; approved changes still leave through the OpsJob
executor and the external action webhook.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from ..contracts import (
    ADAPTER_CONTRACT_VERSION,
    AdapterDescriptor,
    EvidenceBundle,
    InfrastructureResource,
    VerificationResult,
)
from ..registry import ADAPTER_REGISTRY

ADAPTER_ID_PREFIX = "linux-host"
SUPPORTED_EVIDENCE_TYPES = ("cpu", "memory", "disk", "zfs", "smart", "systemd", "journal", "network", "backup")
SAFE_DESCRIPTOR_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,95}$")
PRIVATE_ALLOW_ENV = "OPSFORGE_ALLOW_PRIVATE_AGENTS"
DEFAULT_TIMEOUT_SECONDS = 10.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _private_agents_allowed() -> bool:
    return os.getenv(PRIVATE_ALLOW_ENV, "false").lower() in {"1", "true", "yes", "on"}


def validate_agent_endpoint(url: str) -> str:
    """Validate a host agent endpoint before any request is built from it.

    Only http and https are accepted and credentials in the URL are rejected.
    IP-literal endpoints are checked against loopback, private, reserved,
    link-local, multicast and unspecified ranges, which are refused unless the
    operator explicitly enables them with OPSFORGE_ALLOW_PRIVATE_AGENTS=true
    (host agents normally live on private networks, so production deployments
    opt in once for the whole environment). Hostname endpoints are not
    resolved here: construction must work without DNS, and resolution is
    deferred to request time where the same opt-in rule applies operationally.
    """
    raw = str(url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"host agent endpoint must use http or https: {raw!r}")
    if not parsed.hostname:
        raise ValueError(f"host agent endpoint has no hostname: {raw!r}")
    if parsed.username or parsed.password:
        raise ValueError("host agent endpoint must not embed credentials; use a token env instead")
    try:
        addresses = {ipaddress.ip_address(parsed.hostname)}
    except ValueError:
        return raw  # hostname endpoint: resolution happens at request time
    if not _private_agents_allowed():
        for address in addresses:
            if (
                address.is_loopback
                or address.is_private
                or address.is_reserved
                or address.is_link_local
                or address.is_multicast
                or address.is_unspecified
            ):
                raise ValueError(
                    f"host agent endpoint is a refused address ({address}); "
                    f"set {PRIVATE_ALLOW_ENV}=true to allow private network agents"
                )
    return raw


def _descriptor_id(resource_id: str) -> str:
    raw = re.sub(r"[^a-zA-Z0-9_.:-]+", "-", str(resource_id or "").strip()).strip("-")
    candidate = f"{ADAPTER_ID_PREFIX}-{raw.lower()}"[:96]
    if not SAFE_DESCRIPTOR_ID.fullmatch(candidate):
        candidate = f"{ADAPTER_ID_PREFIX}-{abs(hash(raw)) % 10_000_000}"
    return candidate


class LinuxHostAdapter:
    """Adapter bound to one host agent endpoint."""

    def __init__(
        self,
        *,
        endpoint: str,
        token: str = "",
        resource_id: str = "",
        display_name: str = "",
        timeout_seconds: float | None = None,
        verify_ssl: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.endpoint = validate_agent_endpoint(endpoint)
        self.token = str(token or "").strip()
        self.timeout_seconds = float(timeout_seconds or os.getenv("HOST_AGENT_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS)))
        self.verify_ssl = verify_ssl
        self._transport = transport
        safe_id = _descriptor_id(resource_id or urlparse(self.endpoint).hostname or "host")
        self.descriptor = AdapterDescriptor(
            id=safe_id,
            domain="virtual_machine",
            display_name=display_name or f"Linux host {resource_id or safe_id}",
            version="1.0.0",
            provider="opsforge-host-agent",
            supported_products=("linux",),
            read_only=True,
        )

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, verify=self.verify_ssl, transport=self._transport) as client:
                response = await client.post(f"{self.endpoint}{path}", json=payload, headers=self._headers())
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(f"host agent {self.endpoint}{path} call failed: {exc}") from exc
        except OSError as exc:
            raise RuntimeError(f"host agent {self.endpoint}{path} unreachable: {exc}") from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise RuntimeError(f"host agent {self.endpoint}{path} returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise RuntimeError(f"host agent {self.endpoint}{path} must return an object")
        return data

    async def discover(self, request: dict[str, Any]) -> list[InfrastructureResource]:
        payload = await self._post(
            "/discover",
            {
                "contract_version": ADAPTER_CONTRACT_VERSION,
                "adapter_id": self.descriptor.id,
                "account_ref": str(request.get("account_ref") or ""),
                "regions": list(request.get("regions") or []),
                "filters": dict(request.get("filters") or {}),
                "read_only": True,
            },
        )
        hosts = payload.get("resources")
        if not isinstance(hosts, list):
            raise RuntimeError("host agent /discover must return a resources list")
        resources: list[InfrastructureResource] = []
        for item in hosts:
            if not isinstance(item, dict):
                continue
            resource = InfrastructureResource(
                id=str(item.get("id") or self.descriptor.id),
                domain="virtual_machine",
                name=str(item.get("name") or item.get("id") or self.descriptor.display_name),
                provider="opsforge-host-agent",
                subtype="linux",
                environment=str(item.get("environment") or "unknown"),
                location=str(item.get("location") or "external"),
                business_service=str(item.get("business_service") or ""),
                criticality=str(item.get("criticality") or "medium"),
                endpoint_ref=self.endpoint,
                labels={str(k): str(v) for k, v in (item.get("labels") or {}).items()},
                facts=dict(item.get("facts") or {}),
            )
            resource.validate()
            resources.append(resource)
        return resources

    async def collect_evidence(self, resource: InfrastructureResource, request: dict[str, Any]) -> EvidenceBundle:
        requested = [str(t) for t in (request.get("evidence_types") or list(SUPPORTED_EVIDENCE_TYPES))]
        types = [t for t in requested if t in SUPPORTED_EVIDENCE_TYPES] or list(SUPPORTED_EVIDENCE_TYPES)
        payload = await self._post(
            "/evidence",
            {
                "contract_version": ADAPTER_CONTRACT_VERSION,
                "adapter_id": self.descriptor.id,
                "resource": {"id": resource.id, "domain": resource.domain},
                "intent": str(request.get("intent") or "health_check"),
                "evidence_types": types,
                "deadline_seconds": int(request.get("deadline_seconds") or max(5, self.timeout_seconds)),
                "read_only": True,
            },
        )
        errors = [dict(item) for item in (payload.get("errors") or []) if isinstance(item, dict)]
        bundle = EvidenceBundle(
            resource_id=resource.id,
            domain="virtual_machine",
            observed_at=str(payload.get("observed_at") or _now()),
            health=str(payload.get("health") or ("degraded" if errors else "unknown")).lower(),
            signals=[dict(item) for item in (payload.get("signals") or []) if isinstance(item, dict)],
            metrics=dict(payload.get("metrics") or {}),
            events=[dict(item) for item in (payload.get("events") or []) if isinstance(item, dict)],
            dependencies=[dict(item) for item in (payload.get("dependencies") or []) if isinstance(item, dict)],
            collection_errors=errors,
        )
        bundle.validate()
        return bundle

    async def verify(
        self,
        resource: InfrastructureResource,
        receipt: dict[str, Any],
        criteria: list[str],
    ) -> VerificationResult:
        payload = await self._post(
            "/verify",
            {
                "contract_version": ADAPTER_CONTRACT_VERSION,
                "adapter_id": self.descriptor.id,
                "resource": {"id": resource.id, "domain": resource.domain},
                "receipt": dict(receipt or {}),
                "success_criteria": [str(item) for item in criteria or []],
                "read_only": True,
            },
        )
        checks = [dict(item) for item in (payload.get("checks") or []) if isinstance(item, dict)]
        status = str(payload.get("status") or ("completed" if checks else "unknown")).lower()
        if status not in {"completed", "failed", "unknown"}:
            status = "unknown"
        recovered = payload.get("recovered")
        if not isinstance(recovered, bool):
            recovered = None
        result = VerificationResult(
            resource_id=resource.id,
            recovered=recovered,
            status=status,
            checked_at=str(payload.get("checked_at") or _now()),
            checks=checks,
            message=str(payload.get("message") or "")[:1000],
        )
        result.validate()
        return result


def adapters_from_env(environ: dict[str, str] | None = None) -> list[LinuxHostAdapter]:
    """Build adapters from the HOST_AGENTS_JSON environment declaration.

    Expected shape::

        [{"id": "db-host-1", "url": "https://db-host-1.internal:9117",
          "token_env": "HOST_AGENT_TOKEN_DB1", "name": "Database host 1"}]
    """
    env = environ if environ is not None else os.environ
    raw = env.get("HOST_AGENTS_JSON", "") or "[]"
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"HOST_AGENTS_JSON is not valid JSON: {exc}") from exc
    adapters: list[LinuxHostAdapter] = []
    for item in parsed or []:
        if not isinstance(item, dict) or not item.get("url"):
            continue
        token_env = str(item.get("token_env") or "")
        adapters.append(
            LinuxHostAdapter(
                endpoint=str(item["url"]),
                token=env.get(token_env, "") if token_env else "",
                resource_id=str(item.get("id") or ""),
                display_name=str(item.get("name") or ""),
                verify_ssl=str(item.get("verify_ssl") or "true").lower() in {"1", "true", "yes", "on"},
            )
        )
    return adapters


def register_host_adapters_from_env(environ: dict[str, str] | None = None) -> list[str]:
    """Register every declared host adapter; safe to call again on startup."""
    registered: list[str] = []
    for adapter in adapters_from_env(environ):
        ADAPTER_REGISTRY.register(adapter, replace=True)
        registered.append(adapter.descriptor.id)
    return registered
