"""Full-stack infrastructure resource adapter.

Besides the Kubernetes resource entry points, this file covers: databases, virtual machines, middleware, storage, cloud resources, and networks.
Adapters are only responsible for discovering resources, collecting low-risk health evidence, and generating standardized finding; ; real changes must
still go through OpsJob, the action catalog, external controlled executors, human confirmation, and audit.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import socket
import tempfile
import time
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse
from pathlib import Path

import httpx

from backend.app.adapters import ADAPTER_REGISTRY, adapter_contract_payload


RESOURCE_TYPE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "database",
        "name": "Database",
        "description": "MySQL, PostgreSQL, Oracle, Redis, MongoDB, Elasticsearch and other data services.",
        "evidence": ["db_connectivity", "db_slow_queries", "db_locks", "db_replication", "db_capacity", "db_backup_status"],
        "typical_actions": ["db_restart_instance", "db_kill_session", "db_expand_storage", "db_failover", "db_apply_parameter"],
    },
    {
        "id": "virtual_machine",
        "name": "Virtual Machine / Host",
        "description": "VMware, OpenStack, Harvester, ECS, bare-metal Linux/Windows and other compute nodes.",
        "evidence": ["vm_agent_status", "vm_system_metrics", "vm_service_status", "vm_disk_usage", "vm_security_baseline"],
        "typical_actions": ["vm_restart_service", "vm_reboot", "vm_expand_disk", "vm_run_approved_script", "vm_snapshot"],
    },
    {
        "id": "middleware",
        "name": "Middleware",
        "description": "Kafka, RabbitMQ, Nacos, Redis Cluster, ELK and other cross-system dependencies.",
        "evidence": ["middleware_cluster_health", "middleware_lag", "middleware_topic_status", "middleware_client_errors"],
        "typical_actions": ["middleware_rebalance", "middleware_restart_broker", "middleware_expand_partition"],
    },
    {
        "id": "storage",
        "name": "Enterprise Storage",
        "description": "Generic CSI Storage, Virtualization Platform, NFS, SAN, NAS, Ceph and other storage backends.",
        "evidence": ["storage_pool_capacity", "storage_latency", "storage_snapshot", "storage_path_acl"],
        "typical_actions": ["storage_expand_volume", "storage_fix_acl", "storage_restore_snapshot"],
    },
    {
        "id": "cloud_service",
        "name": "Cloud Resources",
        "description": "Alibaba Cloud, generic cloud, private cloud, and organization cloud service resources.",
        "evidence": ["cloud_instance_status", "cloud_quota", "cloud_security_group", "cloud_billing_risk"],
        "typical_actions": ["cloud_scale_instance", "cloud_attach_disk", "cloud_adjust_security_group"],
    },
    {
        "id": "network",
        "name": "Network",
        "description": "Switching/routing, links,DNS, load balancing,ACL and security policies, among other network resources.",
        "evidence": ["network_topology", "network_interface_state", "network_latency", "network_packet_loss", "network_routing", "network_dns", "network_load_balancer", "network_policy", "network_recent_changes"],
        "typical_actions": ["network_apply_policy", "network_switch_route", "network_update_load_balancer", "network_restore_interface"],
    },
]

DOMESTIC_PROVIDER_CATALOG: list[dict[str, Any]] = [
    {
        "id": "aliyun", "name": "Alibaba Cloud", "kind": "public_cloud", "recommended": True,
        "products": ["ECS", "ACK", "RDS", "PolarDB", "OceanBase", "SLB", "NAS", "OSS", "SLS", "ARMS", "CloudMonitor", "RocketMQ"],
    },
    {
        "id": "huawei-cloud", "name": "Huawei Cloud", "kind": "public_cloud",
        "products": ["ECS", "CCE", "RDS", "GaussDB", "DCS", "ELB", "OBS", "Cloud Eye", "LTS"],
    },
    {
        "id": "tencent-cloud", "name": "Tencent Cloud", "kind": "public_cloud",
        "products": ["CVM", "TKE", "CDB", "TDSQL", "CLB", "CFS", "COS", "CLS", "Cloud Monitor"],
    },
    {
        "id": "domestic-database", "name": "Domestic Databases", "kind": "database",
        "products": ["OceanBase", "GaussDB", "TiDB", "Dameng", "KingbaseES", "GBase"],
    },
    {
        "id": "domestic-middleware", "name": "Domestic Middleware", "kind": "middleware",
        "products": ["RocketMQ", "Kafka", "Redis", "Nacos", "Sentinel", "TongLINK/Q", "TongTech TongRDS"],
    },
    {
        "id": "domestic-storage", "name": "Domestic Storage", "kind": "storage",
        "products": ["Huawei OceanStor/Dorado", "Sangfor aSAN/HCI", "Inspur AS13000", "Ceph", "NFS", "Generic CSI"],
    },
    {
        "id": "private-compute", "name": "Private Cloud and Virtualization", "kind": "virtual_machine",
        "products": ["OpenStack", "Sangfor HCI", "Huawei FusionCompute", "VMware", "Harvester", "Bare Metal"],
    },
    {
        "id": "domestic-network", "name": "Domestic Network and Security", "kind": "network",
        "products": ["Huawei CloudEngine", "H3C Comware", "Ruijie RGOS", "Sangfor AD/AF", "Alibaba Cloud CEN/SLB", "Generic SDN/OpenConfig"],
    },
]


DEFAULT_THRESHOLDS = {
    "cpu_percent": 85,
    "memory_percent": 88,
    "disk_percent": 85,
    "connections_percent": 85,
    "replication_lag_seconds": 60,
    "slow_query_count": 20,
    "lock_wait_seconds": 30,
}

SECRET_KEYS = re.compile(r"(?i)(password|passwd|secret|token|api[_-]?key|private[_-]?key|credential)")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_id(value: str, fallback: str) -> str:
    raw = re.sub(r"[^a-zA-Z0-9_.:-]+", "-", str(value or fallback).strip()).strip("-")
    return raw[:96] or fallback


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return value.get("resources") or value.get("items") or value.get("targets") or []
    return []


def _json_env(name: str, default: str = "[]") -> Any:
    raw = os.getenv(name, default) or default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return []


def _runtime_inventory_path() -> Path:
    return Path(os.getenv("INFRASTRUCTURE_INVENTORY_STORE_PATH", "/var/lib/opsforge/infrastructure-resources.json"))


def _runtime_inventory() -> list[dict[str, Any]]:
    path = _runtime_inventory_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return []
    return [item for item in _as_list(payload) if isinstance(item, dict)]


def redact_sensitive(value: Any) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if SECRET_KEYS.search(str(key)):
                result[key] = "***"
            else:
                result[key] = redact_sensitive(item)
        return result
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, str):
        value = re.sub(r"(?i)(password|token|secret|api[_-]?key)=([^\s&]+)", r"\1=***", value)
        return value[:3000]
    return value


def _normalize_resource(raw: dict[str, Any], *, default_type: str) -> dict[str, Any]:
    rtype = str(raw.get("type") or raw.get("resource_type") or raw.get("domain") or default_type).strip().lower()
    if rtype in {"db", "mysql", "postgres", "postgresql", "oracle", "redis", "mongodb", "elasticsearch"}:
        subtype = rtype if rtype != "db" else str(raw.get("engine") or raw.get("provider") or "database").lower()
        rtype = "database"
    elif rtype in {"vm", "host", "server", "ecs", "virtualmachine"}:
        subtype = str(raw.get("provider") or raw.get("os") or "vm").lower()
        rtype = "virtual_machine"
    else:
        subtype = str(raw.get("subtype") or raw.get("engine") or raw.get("provider") or rtype).strip().lower()
    host = str(raw.get("host") or raw.get("hostname") or "").strip()
    endpoint = str(raw.get("endpoint") or raw.get("url") or raw.get("dsn") or "").strip()
    if endpoint and not host:
        parsed = urlparse(endpoint if "://" in endpoint else f"tcp://{endpoint}")
        host = parsed.hostname or ""
    port = raw.get("port")
    if port is None and endpoint:
        parsed = urlparse(endpoint if "://" in endpoint else f"tcp://{endpoint}")
        port = parsed.port
    name = str(raw.get("name") or raw.get("display_name") or raw.get("id") or host or endpoint or f"{rtype}-resource").strip()
    resource_id = _safe_id(
        str(raw.get("id") or raw.get("resource_id") or name),
        f"{rtype}-{hashlib.sha1(name.encode('utf-8')).hexdigest()[:10]}",
    )
    return {
        "id": resource_id,
        "name": name,
        "type": rtype,
        "subtype": subtype or rtype,
        "provider": str(raw.get("provider") or subtype or rtype),
        "environment": str(raw.get("environment") or raw.get("env") or "unknown"),
        "cluster": str(raw.get("cluster") or raw.get("cluster_id") or raw.get("region") or "external"),
        "namespace": str(raw.get("namespace") or raw.get("project") or ""),
        "business_service": str(raw.get("business_service") or raw.get("service") or raw.get("app") or ""),
        "owner": str(raw.get("owner") or raw.get("team") or ""),
        "criticality": str(raw.get("criticality") or raw.get("tier") or "medium"),
        "host": host,
        "port": int(port) if str(port or "").isdigit() else None,
        "endpoint": endpoint,
        "health_url": str(raw.get("health_url") or raw.get("probe_url") or ""),
        "metrics": raw.get("metrics") or raw.get("current_metrics") or {},
        "thresholds": {**DEFAULT_THRESHOLDS, **(raw.get("thresholds") or {})},
        "cmdb_id": str(raw.get("cmdb_id") or raw.get("asset_id") or ""),
        "tags": [str(item) for item in raw.get("tags") or []],
        "enabled": bool(raw.get("enabled", True)),
        "actions_enabled": bool(raw.get("actions_enabled", False)),
        "raw": redact_sensitive(raw),
    }


def load_resources() -> list[dict[str, Any]]:
    resources: list[dict[str, Any]] = []
    for item in _as_list(_json_env("INFRASTRUCTURE_RESOURCES_JSON", "[]")):
        if isinstance(item, dict):
            resources.append(_normalize_resource(item, default_type=str(item.get("type") or "external")))
    for item in _as_list(_json_env("DATABASE_TARGETS_JSON", "[]")):
        if isinstance(item, dict):
            resources.append(_normalize_resource(item, default_type="database"))
    for item in _as_list(_json_env("VM_TARGETS_JSON", "[]")):
        if isinstance(item, dict):
            resources.append(_normalize_resource(item, default_type="virtual_machine"))
    for item in _as_list(_json_env("MIDDLEWARE_TARGETS_JSON", "[]")):
        if isinstance(item, dict):
            resources.append(_normalize_resource(item, default_type="middleware"))
    for item in _as_list(_json_env("STORAGE_TARGETS_JSON", "[]")):
        if isinstance(item, dict):
            resources.append(_normalize_resource(item, default_type="storage"))
    for item in _as_list(_json_env("CLOUD_RESOURCE_TARGETS_JSON", "[]")):
        if isinstance(item, dict):
            resources.append(_normalize_resource(item, default_type="cloud_service"))
    for item in _as_list(_json_env("NETWORK_TARGETS_JSON", "[]")):
        if isinstance(item, dict):
            resources.append(_normalize_resource(item, default_type="network"))
    for item in _runtime_inventory():
        resources.append(_normalize_resource(item, default_type=str(item.get("type") or "external")))

    dedup: dict[str, dict[str, Any]] = {}
    for item in resources:
        if item.get("enabled", True):
            dedup[item["id"]] = item
    return sorted(dedup.values(), key=lambda item: (item["type"], item["cluster"], item["name"]))


def providers_payload() -> dict[str, Any]:
    resources = load_resources()
    counts: dict[str, int] = {}
    for item in resources:
        counts[item["type"]] = counts.get(item["type"], 0) + 1
    return {
        "status": "ok",
        "catalog": deepcopy(RESOURCE_TYPE_CATALOG),
        "provider_catalog": deepcopy(DOMESTIC_PROVIDER_CATALOG),
        "adapters": configured_adapters(),
        "resources": [redact_sensitive(item) for item in resources],
        "summary": {
            "total": len(resources),
            "by_type": counts,
            "configured": bool(resources),
            "action_webhook_configured": bool(os.getenv("INFRASTRUCTURE_ACTION_WEBHOOK_URL", "").strip()),
            "discovery_adapters_configured": len(configured_adapters()),
        },
        "configuration": {
            "unified": "INFRASTRUCTURE_RESOURCES_JSON",
            "database": "DATABASE_TARGETS_JSON",
            "virtual_machine": "VM_TARGETS_JSON",
            "middleware": "MIDDLEWARE_TARGETS_JSON",
            "storage": "STORAGE_TARGETS_JSON",
            "cloud_service": "CLOUD_RESOURCE_TARGETS_JSON",
            "network": "NETWORK_TARGETS_JSON",
            "adapter_registry": "INFRASTRUCTURE_ADAPTERS_JSON",
            "runtime_inventory_store": str(_runtime_inventory_path()),
            "action_webhook": "INFRASTRUCTURE_ACTION_WEBHOOK_URL",
        },
        "contracts": {
            "inventory_push": "POST /api/infrastructure/resources/sync",
            "adapter_discovery": "POST /api/infrastructure/discover",
            "read_only_scan": "POST /api/infrastructure/scan",
            "guarded_mutation": "OpsJob -> ApprovalGate -> INFRASTRUCTURE_ACTION_WEBHOOK_URL -> postcondition",
            "credential_rule": "API requests never carry cloud secrets; adapters resolve secret_env/secret-ref server-side.",
        },
        "adapter_sdk": {
            "contract": adapter_contract_payload(),
            "in_process_adapters": ADAPTER_REGISTRY.list(),
            "registered": len(ADAPTER_REGISTRY.list()),
        },
    }


def configured_adapters() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for raw in _as_list(_json_env("INFRASTRUCTURE_ADAPTERS_JSON", "[]")):
        if not isinstance(raw, dict) or not raw.get("id") or not raw.get("discovery_url"):
            continue
        auth_env = str(raw.get("auth_env") or "")
        result.append({
            "id": _safe_id(str(raw.get("id")), "adapter"),
            "provider": str(raw.get("provider") or "custom"),
            "display_name": str(raw.get("display_name") or raw.get("name") or raw.get("id")),
            "resource_types": [str(item) for item in raw.get("resource_types") or []],
            "regions": [str(item) for item in raw.get("regions") or []],
            "auth_mode": str(raw.get("auth_mode") or ("server-secret-env" if auth_env else "workload-identity")),
            "credential_configured": bool(not auth_env or os.getenv(auth_env, "")),
            "enabled": bool(raw.get("enabled", True)),
            "read_only": True,
            "discovery_url_configured": True,
        })
    return result


def sync_inventory(resources: list[dict[str, Any]], *, provider: str, source: str, replace: bool = False) -> dict[str, Any]:
    """Persist normalized inventory facts; credentials and arbitrary actions are rejected."""
    if len(resources) > 5000:
        raise ValueError("a single inventory sync is limited to 5000 resources")
    allowed_types = {str(item["id"]) for item in RESOURCE_TYPE_CATALOG}
    normalized: list[dict[str, Any]] = []
    for raw in resources:
        if not isinstance(raw, dict):
            continue
        if any(SECRET_KEYS.search(str(key)) for key in raw):
            raise ValueError("inventory payload must not contain credentials or secret fields")
        item = _normalize_resource({**raw, "provider": raw.get("provider") or provider}, default_type=str(raw.get("type") or "external"))
        if item["type"] not in allowed_types:
            raise ValueError(f"unsupported resource type: {item['type']}")
        item["inventory_source"] = _safe_id(source or "api", "api")
        item["observed_at"] = _now()
        normalized.append(item)
    previous = [] if replace else _runtime_inventory()
    merged = {
        str(item.get("id")): item
        for item in [*previous, *normalized]
        if isinstance(item, dict) and item.get("id")
    }
    path = _runtime_inventory_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False) as handle:
        json.dump({"version": 1, "updated_at": _now(), "resources": list(merged.values())}, handle, ensure_ascii=False, indent=2)
        temporary = Path(handle.name)
    temporary.replace(path)
    return {
        "status": "synced",
        "accepted": len(normalized),
        "total": len(merged),
        "provider": provider,
        "source": source,
        "replace": replace,
    }


async def discover_adapter_resources(
    adapter_id: str,
    *,
    resource_types: list[str],
    regions: list[str],
    account_ref: str,
    persist: bool,
) -> dict[str, Any]:
    registered = {item["id"]: item for item in ADAPTER_REGISTRY.list()}
    if adapter_id in registered:
        descriptor = registered[adapter_id]
        discovered = await ADAPTER_REGISTRY.discover(adapter_id, {
            "contract_version": adapter_contract_payload()["contract_version"],
            "adapter_id": adapter_id,
            "account_ref": account_ref,
            "resource_types": resource_types or [descriptor["domain"]],
            "regions": regions,
            "read_only": True,
        })
        stamped = [{**item, "adapter_id": adapter_id} for item in discovered]
        sync_result = None
        if persist:
            sync_result = sync_inventory(
                stamped,
                provider=str(descriptor.get("provider") or adapter_id),
                source=f"in-process-adapter:{adapter_id}",
            )
        return {
            "status": "ok",
            "adapter_id": adapter_id,
            "adapter_mode": "in_process_read_only",
            "resource_count": len(stamped),
            "resources": [
                redact_sensitive(_normalize_resource(item, default_type=str(item.get("domain") or "external")))
                for item in stamped
            ],
            "persisted": sync_result,
        }

    raw_adapters = [item for item in _as_list(_json_env("INFRASTRUCTURE_ADAPTERS_JSON", "[]")) if isinstance(item, dict)]
    adapter = next((item for item in raw_adapters if str(item.get("id")) == adapter_id and item.get("enabled", True)), None)
    if not adapter:
        raise ValueError(f"unknown or disabled infrastructure adapter: {adapter_id}")
    allowed_types = {str(item["id"]) for item in RESOURCE_TYPE_CATALOG}
    requested_types = [item for item in resource_types if item in allowed_types]
    auth_env = str(adapter.get("auth_env") or "")
    headers = {"Content-Type": "application/json", "X-OpsForge-Adapter": adapter_id}
    if auth_env:
        credential = os.getenv(auth_env, "")
        if not credential:
            raise ValueError(f"adapter credential environment {auth_env!r} is not configured")
        headers["Authorization"] = f"Bearer {credential}"
    request_body = {
        "contract_version": "opsforge.infrastructure.discovery/v1",
        "adapter_id": adapter_id,
        "account_ref": account_ref,
        "resource_types": requested_types or list(adapter.get("resource_types") or []),
        "regions": regions or list(adapter.get("regions") or []),
        "read_only": True,
    }
    timeout = max(5, min(int(os.getenv("INFRASTRUCTURE_DISCOVERY_TIMEOUT_SECONDS", "45")), 180))
    async with httpx.AsyncClient(timeout=timeout, verify=os.getenv("INFRASTRUCTURE_VERIFY_SSL", "true").lower() in {"1", "true", "yes", "on"}) as client:
        response = await client.post(str(adapter["discovery_url"]), json=request_body, headers=headers)
        response.raise_for_status()
        payload = response.json()
    discovered = [item for item in _as_list(payload) if isinstance(item, dict)]
    sync_result = None
    if persist:
        sync_result = sync_inventory(discovered, provider=str(adapter.get("provider") or adapter_id), source=f"adapter:{adapter_id}")
    return {
        "status": "ok",
        "adapter_id": adapter_id,
        "resource_count": len(discovered),
        "resources": [redact_sensitive(_normalize_resource(item, default_type=str(item.get("type") or "external"))) for item in discovered],
        "persisted": sync_result,
    }


async def _tcp_probe(host: str, port: int | None, timeout: float = 2.5) -> dict[str, Any]:
    if not host or not port:
        return {"status": "skipped", "message": "host/port not configured"}
    started = time.perf_counter()
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, int(port), family=socket.AF_UNSPEC), timeout=timeout)
        writer.close()
        await writer.wait_closed()
        return {"status": "ok", "latency_ms": round((time.perf_counter() - started) * 1000, 1)}
    except Exception as exc:
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


async def _http_probe(url: str, timeout: float = 4.0) -> dict[str, Any]:
    if not url:
        return {"status": "skipped", "message": "health_url not configured"}
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout, verify=os.getenv("INFRASTRUCTURE_VERIFY_SSL", "true").lower() in {"1", "true", "yes", "on"}) as client:
            response = await client.get(url)
        return {
            "status": "ok" if response.status_code < 500 else "failed",
            "http_status": response.status_code,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        }
    except Exception as exc:
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def _metric_findings(resource: dict[str, Any]) -> list[dict[str, Any]]:
    metrics = resource.get("metrics") or {}
    thresholds = resource.get("thresholds") or DEFAULT_THRESHOLDS
    findings = []

    def add_if(metric: str, category: str, title: str, unit: str = "%"):
        value = metrics.get(metric)
        threshold = thresholds.get(metric)
        if value is None or threshold is None:
            return
        try:
            if float(value) >= float(threshold):
                findings.append({
                    "category": category,
                    "severity": "P1" if float(value) >= float(threshold) * 1.15 else "P2",
                    "title": title,
                    "summary": f"{resource['name']} {title}: {value}{unit}, threshold {threshold}{unit}",
                    "evidence": {"metric": metric, "value": value, "threshold": threshold},
                })
        except (TypeError, ValueError):
            return

    for metric in ("cpu_percent", "memory_percent", "disk_percent"):
        add_if(metric, f"{resource['type']}_capacity", {"cpu_percent": "CPU usage is too high", "memory_percent": "Memory usage is too high", "disk_percent": "Disk usage is too high"}[metric])
    add_if("connections_percent", "database_connection", "Database connection pool is nearly exhausted")
    add_if("replication_lag_seconds", "database_replication", "Database replication lag is too high", "s")
    add_if("slow_query_count", "database_slow_query", "Slow SQL count anomaly", "")
    add_if("lock_wait_seconds", "database_lock", "Lock wait time is too long", "s")
    return findings


def _default_steps(resource: dict[str, Any], finding: dict[str, Any]) -> list[dict[str, Any]]:
    if resource["type"] == "database":
        return [
            {"title": "Read Database Connection and Instance State", "description": "Check connection count, active sessions, replication role, read-only state, error logs, and recent changes.", "probe": "db_connectivity"},
            {"title": "Locate Database Hotspots", "description": "Analyze slow SQL, query issues: lock waits, long transactions, replication lag, tablespaces, and disk usage.", "probe": "db_runtime_evidence"},
            {"title": "Assess Business Impact and Rollback Conditions", "description": "Combine CMDB call relationships to confirm affected applications, read/write paths, replication failover risk, and recovery criteria.", "probe": "dependency_topology"},
        ]
    if resource["type"] == "virtual_machine":
        return [
            {"title": "Read Host Health Evidence", "description": "Check Agent, CPU, memory, disk,IO, network, system logs, and critical service status.", "probe": "vm_system_metrics"},
            {"title": "Locate Process and System-Level Root Causes", "description": "Confirm whether it is a service failure, full disk, file handle exhaustion, kernel error, unreachable network, or security baseline change.", "probe": "vm_runtime_evidence"},
            {"title": "Select the Minimal Remediation Action", "description": "Prefer restarting the faulty service, expanding the disk, or restoring configuration; a full machine reboot must be double-confirmed as a high-risk action.", "probe": "vm_change_guard"},
        ]
    if resource["type"] == "network":
        return [
            {"title": "Read Network Path Evidence", "description": "Check topology, interface and link state, latency, packet loss, routing,DNS, load balancer members, and recent changes.", "probe": "network_path_evidence"},
            {"title": "Locate the Network Root Cause", "description": "Distinguish physical/virtual links, route convergence,DNS, load balancing,ACL/security policy and upstream dependency failures.", "probe": "network_runtime_evidence"},
            {"title": "Assess Blast Radius and Rollback Path", "description": "Compute affected business services, redundant paths, and rollback conditions, and generate only the minimal network change from the action catalog.", "probe": "network_change_guard"},
        ]
    return [
        {"title": "Read Resource Health Evidence", "description": "Check status, metrics, logs, dependencies, and recent changes.", "probe": "infra_health"},
        {"title": "Assess the Impact Scope", "description": "Combine CMDB, business services, and upstream/downstream dependencies to assess the blast radius.", "probe": "dependency_topology"},
        {"title": "Generate a Controlled Remediation Plan", "description": "Only select actions from the action catalog that are auditable, rollback-capable, and verifiable.", "probe": "infra_action_guard"},
    ]


def _candidate_changes(resource: dict[str, Any], finding: dict[str, Any]) -> list[dict[str, Any]]:
    category = str(finding.get("category") or "")
    rtype = resource["type"]
    base = {
        "resource_id": resource["id"],
        "resource_type": rtype,
        "resource_name": resource["name"],
        "provider": resource.get("provider"),
        "requires_external_executor": True,
        "reason": finding.get("summary") or finding.get("title"),
    }
    if rtype == "database":
        if "capacity" in category or "disk" in str(finding.get("title", "")).lower():
            return [{**base, "type": "db_expand_storage", "risk": "high", "rollback": "Storage expansion is usually irreversible; backup and capacity policy must be confirmed before execution."}]
        if "connection" in category:
            return [{**base, "type": "db_kill_session", "risk": "high", "rollback": "Re-establish the terminated sessions; before execution, confirm the session source and SQL. "}]
        if "replication" in category:
            return [{**base, "type": "db_failover", "risk": "high", "rollback": "Follow the database HA failback or resynchronization runbook."}]
        if "slow_query" in category or "lock" in category:
            return [{**base, "type": "db_apply_parameter", "risk": "high", "rollback": "Restore the parameter snapshot or roll back the change window."}]
        return [{**base, "type": "db_restart_instance", "risk": "high", "rollback": "Follow the pre-startup database snapshot and HA runbook to recover."}]
    if rtype == "virtual_machine":
        if "disk" in str(finding.get("summary", "")).lower() or category.endswith("capacity"):
            return [{**base, "type": "vm_expand_disk", "risk": "high", "rollback": "Disk expansion is usually irreversible; confirm snapshots and filesystem expansion steps before execution."}]
        if "connectivity" in category:
            return [{**base, "type": "vm_reboot", "risk": "high", "rollback": "No in-place rollback; business redundancy and a maintenance window must be confirmed before execution."}]
        return [{**base, "type": "vm_restart_service", "risk": "medium", "rollback": "Restore the service's original startup parameters or revert the configuration."}]
    if rtype == "network":
        summary = str(finding.get("summary") or finding.get("title") or "").lower()
        if "dns" in category or "dns" in summary:
            return [{**base, "type": "network_update_load_balancer", "risk": "high", "rollback": "Restore the pre-change DNS/load balancer configuration snapshot and re-validate resolution and health checks."}]
        if "route" in category or "routing" in category or "route" in summary:
            return [{**base, "type": "network_switch_route", "risk": "high", "rollback": "Restore the pre-change route table, priority, and next-hop snapshot."}]
        if "interface" in category or "link" in category or "link" in summary:
            return [{**base, "type": "network_restore_interface", "risk": "high", "rollback": "Restore the interface admin state,VLAN/aggregation, and link parameter snapshots."}]
        return [{**base, "type": "network_apply_policy", "risk": "high", "rollback": "Restore the pre-change ACL/security policy snapshot and recheck hit counts."}]
    return [{**base, "type": "infra_run_approved_action", "risk": "high", "rollback": "Follow the rollback plan returned by the external executor."}]


async def scan_resources(resource_type: str = "all", resource_id: str = "", *, include_probe: bool = True) -> dict[str, Any]:
    resources = [
        item for item in load_resources()
        if resource_type in {"", "all", "*"} or item["type"] == resource_type
    ]
    if resource_id:
        resources = [item for item in resources if item["id"] == resource_id]
    findings: list[dict[str, Any]] = []
    for resource in resources:
        probes: dict[str, Any] = {}
        if include_probe:
            probes["tcp"] = await _tcp_probe(resource.get("host", ""), resource.get("port"))
            probes["http"] = await _http_probe(resource.get("health_url", ""))
        probe_failed = any((p or {}).get("status") == "failed" for p in probes.values())
        if probe_failed:
            findings.append({
                "id": f"{resource['id']}:connectivity",
                "resource": redact_sensitive(resource),
                "resource_id": resource["id"],
                "resource_type": resource["type"],
                "category": f"{resource['type']}_connectivity",
                "severity": "P1" if resource.get("criticality") in {"high", "core", "p0", "p1"} else "P2",
                "title": f"{resource['name']} connectivity is abnormal",
                "summary": f"{resource['name']} health probe failed; check the network, instance state,Agent or access credentials.",
                "evidence": {"probes": redact_sensitive(probes), "resource": redact_sensitive(resource)},
            })
        for metric_finding in _metric_findings(resource):
            metric_finding.update({
                "id": f"{resource['id']}:{metric_finding['category']}",
                "resource": redact_sensitive(resource),
                "resource_id": resource["id"],
                "resource_type": resource["type"],
                "evidence": {**metric_finding.get("evidence", {}), "probes": redact_sensitive(probes), "resource": redact_sensitive(resource)},
            })
            findings.append(metric_finding)

    for finding in findings:
        resource = next((item for item in resources if item["id"] == finding.get("resource_id")), finding.get("resource") or {})
        finding["ops_plan"] = {
            "id": f"infra-plan-{finding['id'].replace(':', '-')}",
            "title": f"AI SRE dry run: {finding['title']}",
            "summary": finding["summary"],
            "source": "infrastructure",
            "resource_type": finding.get("resource_type"),
            "resource_id": finding.get("resource_id"),
            "target": f"{finding.get('resource_type')}/{finding.get('resource_id')}",
            "cluster": resource.get("cluster", "external"),
            "namespace": resource.get("namespace", ""),
            "evidence": finding.get("evidence") or {},
            "steps": _default_steps(resource, finding),
            "changes": _candidate_changes(resource, finding),
            "requires_confirmation": True,
            "requires_high_risk_confirmation": True,
            "success_criteria": ["infra_probe_healthy", "business_probe_ok", "error_rate_recovered"],
            "risk_note": "Database/virtual machine changes must be submitted through an external controlled executor or an enterprise-approved script; the platform will never treat LLM output as arbitrary commands to execute.",
        }
    return {
        "status": "ok",
        "timestamp": _now(),
        "resource_count": len(resources),
        "finding_count": len(findings),
        "resources": [redact_sensitive(item) for item in resources],
        "findings": findings,
        "summary": {
            "total": len(findings),
            "p1": sum(1 for item in findings if item.get("severity") == "P1"),
            "p2": sum(1 for item in findings if item.get("severity") == "P2"),
            "configured": bool(resources),
        },
    }
