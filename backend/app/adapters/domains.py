"""Unified operation-domain catalog consumed by the API and Web entry gate."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from .database import DATABASE_DOMAIN_SPEC
from .network import NETWORK_DOMAIN_SPEC
from .storage import STORAGE_DOMAIN_SPEC
from .virtual_machine import VIRTUAL_MACHINE_DOMAIN_SPEC


DOMAIN_CATALOG = (
    {
        "id": "kubernetes",
        "name": "Kubernetes",
        "short_name": "K8s",
        "description": "Clusters,Namespace, Workload, Pod, Service, configuration, nodes, and PV/PVC risks.",
        "target_label": "Cluster / Namespace / Workload",
        "adapter_directory": "backend/app/services/cluster_registry.py",
        "skill_namespace": "kubernetes.*",
        "required_evidence": ["logs", "events", "pod_status", "workload", "storage", "service", "node"],
        "verification_contract": ["rollout_complete", "pod_ready", "restart_count_stable", "error_absent"],
        "implementation": "built_in",
    },
    DATABASE_DOMAIN_SPEC,
    VIRTUAL_MACHINE_DOMAIN_SPEC,
    STORAGE_DOMAIN_SPEC,
    {
        "id": "middleware",
        "name": "Middleware",
        "short_name": "Middleware",
        "description": "Cluster, backlog, client, and capacity risks for messaging, registry/config, caching, and logging middleware.",
        "target_label": "Middleware Cluster / Instance",
        "adapter_directory": "backend/app/adapters/middleware",
        "skill_namespace": "middleware.*",
        "required_evidence": ["cluster_health", "lag", "client_errors", "capacity", "recent_changes"],
        "verification_contract": ["cluster_healthy", "lag_recovered", "business_probe_ok"],
        "implementation": "extension_contract",
    },
    {
        "id": "cloud_service",
        "name": "Cloud Resources",
        "short_name": "Cloud",
        "description": "Public and private cloud compute, network, load balancing, quota, and managed service risks.",
        "target_label": "Account / Region / Cloud Resources",
        "adapter_directory": "backend/app/adapters/cloud_service",
        "skill_namespace": "cloud_service.*",
        "required_evidence": ["resource_status", "quota", "network_policy", "monitoring", "recent_changes"],
        "verification_contract": ["resource_healthy", "quota_safe", "business_probe_ok"],
        "implementation": "extension_contract",
    },
    NETWORK_DOMAIN_SPEC,
)


def operations_domain_catalog(counts: dict[str, int] | None = None) -> dict[str, Any]:
    counts = counts or {}
    domains = []
    for raw in DOMAIN_CATALOG:
        item = deepcopy(raw)
        domain_id = str(item["id"])
        count = None if domain_id == "kubernetes" else int(counts.get(domain_id) or 0)
        item["resource_count"] = count
        item["status"] = (
            "ready" if domain_id == "kubernetes"
            else "configured" if count
            else "adapter_ready"
        )
        item.setdefault("implementation", "extension_contract")
        domains.append(item)
    return {
        "contract_version": "opsforge.operations.domain-catalog/v1",
        "default_domain": "kubernetes",
        "domains": domains,
        "routing": {
            "kubernetes": "existing SRE chat and AI inspection pipeline",
            "external": "infrastructure adapter -> evidence -> Skill -> OpsJob -> approval -> webhook -> verification",
        },
    }
