"""Ops Skill registration, matching, and persistence service. 

A Skill is the smallest asset of experience accumulated by frontline operators: it describes the applicable scenarios, the evidence that must be collected, 
which controlled actions it is allowed to map to, and the criteria for successful recovery. A Skill can declare YAML or Shell
actions, but actual execution must still go through the action catalog, step-by-step Human Confirmation, and OpsJob audit. 
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.services.agent_skill_packages import (
    AGENT_SKILL_SPEC,
    AgentSkillPackageError,
    delete_package,
    export_package,
    import_archive,
    normalize_skill_name,
    read_package,
    write_package,
)


DEFAULT_OPERATOR_SKILLS: list[dict[str, Any]] = [
    {
        "id": "skill-volume-permission-recovery",
        "version": "2.1.0",
        "name": "Container Volume Permissions Fix and Republish",
        "category": "storage",
        "summary": "Correlates direct permission errors or indirect logs such as unwritable database/lock/WAL/temp files with the running user, mounts, and Workload configuration, then applies least-privilege YAML fixes step by step with republish verification. ",
        "symptoms": [
            "mkdir", "permission denied", "can't create directory", "read-only file system",
            "path is not writable", "paths_data is not writable",
            "unable to open database file", "can't open database file",
            "attempt to write a readonly database", "database is read-only",
            "failed to create lock file", "failed to open pid file", "failed to create wal",
            "data directory is not writable",
        ],
        "applies_to": ["Pod", "Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob", "PVC", "PV"],
        "evidence_required": ["workload_spec", "pod_security_context"],
        "evidence_any_of": [["current_logs", "previous_logs", "events"]],
        "diagnostic_steps": [
            "Reads the failed container's current/previous logs and Pod status YAML, normalizing failures to open or create database/lock/WAL/PID/temp files into candidate write-path faults. ",
            "Correlates the error path with volumeMounts, image run users, Pod/container securityContext, PVC/PV, and backend access modes; application-layer errors can only form hypotheses and cannot directly prove that root is required. ",
            "Tries in order non-root group permissions with the actual UID/GID, then a restricted root initContainer, and only promotes the actual faulty container to root if those still fail; each stage gets separate approval, republish, and verification. ",
        ],
        "allowed_actions": ["patch_workload", "patch_workload_runtime_security", "replace_immutable_workload", "patch_resource", "apply_manifest", "exec_pod", "exec_node"],
        "success_criteria": ["rollout_complete", "pod_ready", "restart_count_stable", "events_no_new_backoff", "write_errors_absent"],
        "risk": "high",
        "rollback": "Restores the pre-change Workload/PVC snapshot and re-runs the rollout; node or Pod commands use the rollback commands declared item by item in the plan. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "volume-write-permission-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
        "workflow_phases": [
            {
                "id": "target_discovery",
                "must": True,
                "description": "Locks the anomalous Pod, the Workload that owns it, the failed container, and the actual mount path; pauses only when the target does not exist. ",
            },
            {
                "id": "direct_evidence",
                "must": True,
                "description": "Reads ERROR/WARNING, current/previous logs, Pod status, and the Workload securityContext first. ",
            },
            {
                "id": "scenario_recovery",
                "must": True,
                "description": "Selects non-root group permissions, restricted directory repair, or full root fallback based on evidence, submitting only one stage for manual approval at a time. ",
            },
            {
                "id": "recovery_verification",
                "must": True,
                "description": "After republishing, keeps reading new Pods, the rollout, Events, and logs; if not recovered, it must move to the next plan with new evidence. ",
            },
        ],
        "evidence_failure_policy": "Logs the specific error when ordinary logs or supplementary probes fail and continues with other evidence channels; pauses the change only when the target does not exist or Kubernetes read permissions are insufficient. ",
        "completion_contract": "Recovery may be marked successful only when the rollout completes, new Pods are Ready, restart counts are stable, and the original write-path errors disappear. ",
        "progressive_evidence": [
            {
                "stage": "target_discovery",
                "evidence": ["workload_spec", "pod_security_context", "last_state"],
                "stop_when": "Pauses when the target Workload or failed container does not exist; otherwise it must continue. ",
            },
            {
                "stage": "failure_signature",
                "evidence": ["current_logs", "previous_logs", "events"],
                "any_of": True,
                "stop_when": "Enters scenario recovery once any log or Events have provided a correlatable write-path error. ",
            },
            {
                "stage": "storage_correlation",
                "evidence": ["storage_chain", "pvc_binding"],
                "optional": True,
                "stop_when": "Stops expanding evidence collection once local logs, mounts, and securityContext have closed the permission Root Cause. ",
            },
        ],
    },
    {
        "id": "skill-crashloop-root-cause",
        "version": "2.1.0",
        "name": "CrashLoop Root Cause Triage",
        "category": "runtime",
        "summary": "Non-terminal routing Skill: triages CrashLoopBackOff into OOM, probe, configuration, mount, permissions, image, and dependency failures, and hands control to the executable recovery Skill that best matches the evidence. ",
        "symptoms": ["CrashLoopBackOff", "Back-off restarting", "exit code 137", "probe failed"],
        "applies_to": ["Pod", "Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob"],
        "evidence_required": ["last_state", "workload_spec"],
        "evidence_any_of": [["current_logs", "previous_logs", "events"]],
        "diagnostic_steps": [
            "Reads current/previous logs and lastState, determining the exit code and signal first. ",
            "Merges Events, images, mounts, probes, dependency timeouts, and recent releases along a timeline. ",
            "Once candidate Root Causes are formed, control must switch to the best-matching specific recovery Skill; this Skill owns no write actions and cannot serve as the final execution conclusion. ",
        ],
        "allowed_actions": [],
        "success_criteria": ["pod_ready", "restart_count_stable", "events_no_new_backoff"],
        "risk": "medium",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "execution_ready": False,
        "skill_type": "router",
        "routing_only": True,
        "handoff_required": True,
        "workflow_phases": [
            {
                "id": "target_discovery",
                "must": True,
                "description": "Confirms the target Workload, anomalous Pod, and failed container; stops only when the target does not exist. ",
            },
            {
                "id": "failure_signature",
                "must": True,
                "description": "Reads ERROR/WARNING, current/previous logs, lastState, and Events first; a single channel failing must not end the process. ",
            },
            {
                "id": "scenario_routing",
                "must": True,
                "description": "Routes evidence to specific Skills such as permissions, PVC/PV, OOM, probes, configuration, images, or dependencies. ",
            },
            {
                "id": "handoff",
                "must": True,
                "description": "Must not propose or execute changes before a specific Skill takes over; when evidence is missing, proactively collects more and re-routes. ",
            },
        ],
        "evidence_failure_policy": "Any ordinary evidence-gathering failure is logged and other channels continue; pauses only when the target does not exist or read RBAC is missing. ",
        "completion_contract": "This Skill is complete only after a successful handoff to a specific Root Cause Skill, which does not mean the fault is recovered; change approval and Recovery Verification are still required in the end. ",
        "progressive_evidence": [
            {
                "stage": "target_discovery",
                "evidence": ["last_state", "workload_spec"],
                "stop_when": "Pauses when the target does not exist; otherwise continues reading failure signatures. ",
            },
            {
                "stage": "failure_signature",
                "evidence": ["current_logs", "previous_logs", "events"],
                "any_of": True,
                "stop_when": "Re-routes immediately once any evidence is sufficient to distinguish candidate Root Causes. ",
            },
            {
                "stage": "scenario_handoff",
                "evidence": ["recent_changes"],
                "optional": True,
                "stop_when": "Reads recent changes only when the first two phases cannot distinguish the Root Cause; it must then hand off and never stop at this Skill. ",
            },
        ],
    },
    {
        "id": "skill-storage-pvc-pv",
        "version": "2.0.0",
        "name": "PVC/PV Storage Path Repair",
        "category": "storage",
        "summary": "Handles missing PVC, Pending, unbound PV, mount failures, and directory permission issues. ",
        "symptoms": ["FailedMount", "FailedAttachVolume", "persistentvolumeclaim not found", "no persistent volumes available", "read-only file system"],
        "applies_to": ["Pod", "PVC", "PV", "StatefulSet", "Job", "CronJob"],
        "evidence_required": ["storage_chain", "events", "workload_spec"],
        "evidence_any_of": [["pvc_binding", "storage_class"]],
        "diagnostic_steps": [
            "Reads real state along Pod volume -> PVC -> PV -> StorageClass/CSI. ",
            "Distinguishes missing PVC, unbound PVC, PV permission/path errors, and CSI component anomalies. ",
            "Static PVs may only use platform-preconfigured templates, preventing the AI from fabricating storage paths. ",
        ],
        "allowed_actions": ["create_pvc", "create_pv", "patch_workload_volume", "patch_workload"],
        "success_criteria": ["pvc_bound", "mount_events_absent", "pod_ready"],
        "risk": "high",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "pvc-pv-binding-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-memory-oom-recovery",
        "version": "1.0.0",
        "name": "OOM and Memory Limit Recovery",
        "category": "runtime",
        "summary": "After OOM is proven with lastState, exit codes, Events, live memory, and Workload limits, dynamically computes a bounded memory growth patch and keeps verifying. ",
        "symptoms": ["OOMKilled", "exit code 137", "out of memory", "memory limit", "out of memory"],
        "applies_to": ["Pod", "Deployment", "StatefulSet", "DaemonSet"],
        "evidence_required": ["last_state", "workload_spec"],
        "evidence_any_of": [["pod_metrics", "events", "previous_logs"]],
        "diagnostic_steps": [
            "Confirms terminated.reason=OOMKilled or exitCode=137, excluding node-level evictions and voluntary application exits. ",
            "Compares actual peaks, requests/limits, Node Pressure, and historical baselines, computing the minimal growth value within platform memory bounds. ",
            "After the patch is manually approved, waits for new Pods to become Ready and confirms OOM no longer occurs, restarts are stable, and business probes are healthy. ",
        ],
        "allowed_actions": ["patch_workload"],
        "success_criteria": ["rollout_complete", "pod_ready", "restart_count_stable", "oom_absent"],
        "risk": "medium",
        "rollback": "Restores the pre-change Workload resources snapshot and re-runs the rollout. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "evidence-runbook-oom-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-probe-slow-start-recovery",
        "version": "1.0.0",
        "name": "Probe and Slow Start Recovery",
        "category": "runtime",
        "summary": "Distinguishes real application crashes, wrong port/path, and overly slow startup, and generates a bounded startupProbe patch only when live probe configuration and the failure timeline support it. ",
        "symptoms": ["liveness probe failed", "readiness probe failed", "startup probe failed", "connection refused", "context deadline exceeded"],
        "applies_to": ["Pod", "Deployment", "StatefulSet", "DaemonSet"],
        "evidence_required": ["workload_spec", "events"],
        "evidence_any_of": [["current_logs", "previous_logs", "service_endpoints"]],
        "diagnostic_steps": [
            "Verifies the probe port, path, scheme, named ports, and the container's actual listening configuration. ",
            "Compares the first Ready time against failureThreshold/periodSeconds; only slow start justifies widening the startupProbe window. ",
            "After the rollout, verifies new Pods are Ready, Endpoints appear, and no more probe failed Events are produced. ",
        ],
        "allowed_actions": ["patch_workload"],
        "success_criteria": ["rollout_complete", "pod_ready", "endpoint_ready", "probe_failures_absent"],
        "risk": "medium",
        "rollback": "Restores the original probe configuration and re-runs the rollout. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "evidence-runbook-probe-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-image-pull-runtime-recovery",
        "version": "1.0.0",
        "name": "Image Pull and Runtime Architecture Recovery",
        "category": "delivery",
        "summary": "Handles ErrImagePull/ImagePullBackOff, authentication, missing images, and amd64/arm64 mismatches; uses only platform-approved Credentials references or stable image mappings. ",
        "symptoms": ["ErrImagePull", "ImagePullBackOff", "pull access denied", "unauthorized", "exec format error", "no matching manifest"],
        "applies_to": ["Pod", "Deployment", "StatefulSet", "DaemonSet", "ServiceAccount"],
        "evidence_required": ["events", "workload_spec"],
        "evidence_any_of": [["recent_changes", "node_labels", "registry_connectivity"]],
        "diagnostic_steps": [
            "Distinguishes authentication, missing image, network, rate limiting, and node architecture mismatch from Events. ",
            "References only DEFAULT_IMAGE_PULL_SECRET or approved image mappings; never reads Secret plaintext and never guesses image tags. ",
            "After republishing, verifies the image has been pulled, new Pods are Ready, and there are no new pull-failure events. ",
        ],
        "allowed_actions": ["patch_workload", "patch_service_account", "rollback_workload"],
        "success_criteria": ["image_pulled", "image_platform_matches_node", "pod_ready"],
        "risk": "high",
        "rollback": "Restores the original ServiceAccount/imagePullSecrets or the previous image revision. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "evidence-runbook-image-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-cpu-capacity-recovery",
        "version": "1.0.0",
        "name": "CPU Saturation and Replica Capacity Recovery",
        "category": "capacity",
        "summary": "Combines CPU/throttling, traffic, latency, HPA, and dependency capacity; proposes a single-step scale-out only for horizontally scalable Workloads and watches the blast radius. ",
        "symptoms": ["high cpu", "cpu throttling", "cpu saturation", "latency high", "high CPU"],
        "applies_to": ["Deployment", "StatefulSet", "HPA"],
        "evidence_required": ["pod_metrics", "workload_spec"],
        "evidence_any_of": [["hpa", "traffic_baseline", "dependency_latency"]],
        "diagnostic_steps": [
            "Confirms CPU saturation coincides in time with latency/error rates, excluding single-Pod hotspots, downstream blocking, and error loops. ",
            "Checks HPA, quotas, downstream capacity, and maximum replica bounds; adds only one replica by default. ",
            "After scaling out, verifies that CPU, latency, and error rates recover; if not, switches Root Cause instead of continuing to scale blindly. ",
        ],
        "allowed_actions": ["scale_out", "patch_hpa"],
        "success_criteria": ["pod_ready", "cpu_below_threshold", "latency_recovered", "error_rate_recovered"],
        "risk": "medium",
        "rollback": "Restores the original replica count or HPA bounds. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "evidence-runbook-cpu-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-rollout-regression-recovery",
        "version": "1.0.0",
        "name": "Release Regression and Stable Version Recovery",
        "category": "delivery",
        "summary": "Correlates the fault timeline with rollout/revision/image changes and rolls back only to a genuinely observed or approved stable version. ",
        "symptoms": ["ProgressDeadlineExceeded", "rollout failed", "new ReplicaSet", "post-release anomaly", "revision regression"],
        "applies_to": ["Deployment", "StatefulSet", "DaemonSet", "Rollout"],
        "evidence_required": ["recent_changes", "workload_spec"],
        "evidence_any_of": [["events", "previous_logs"]],
        "diagnostic_steps": [
            "Aligns fault start time, revisions, image digests, ConfigMap/Secret versions, and health differences between old and new Pods. ",
            "Selects only stable immutable images or templates from release history; the model never fabricates rollback versions. ",
            "After approval, verifies rollout, Ready/Available, replica restarts, and business SLIs. ",
        ],
        "allowed_actions": ["rollback_workload", "abort_progressive_rollout"],
        "success_criteria": ["rollout_complete", "pod_ready", "restart_count_stable", "error_rate_recovered"],
        "risk": "high",
        "rollback": "Re-applies the revision saved before the change; for canary releases, restores the stableRS. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "evidence-runbook-rollout-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-node-pressure-containment",
        "version": "1.0.0",
        "name": "Node Pressure Isolation and Workload Migration",
        "category": "node",
        "summary": "After node-level faults are proven with Node Conditions, capacity, system Pods, and Events, first cordons to limit the blast radius, then performs Controlled migration according to PDBs. ",
        "symptoms": ["NodeNotReady", "DiskPressure", "MemoryPressure", "PIDPressure", "node pressure"],
        "applies_to": ["Node", "Pod", "DaemonSet"],
        "evidence_required": ["node_conditions", "events"],
        "evidence_any_of": [["node_capacity", "system_pods"]],
        "diagnostic_steps": [
            "Confirms the pressure comes from the target node rather than a single container, and lists affected Workloads and redundant replicas. ",
            "Cordon requires manual approval first; evictions must respect PDBs, and single-replica or local-disk Workloads are not auto-migrated by default. ",
            "After the node is Ready and pressure conditions clear, uncordon requires separate approval, and Workload rebalancing is verified. ",
        ],
        "allowed_actions": ["cordon_node", "evict_pod", "uncordon_node"],
        "success_criteria": ["node_condition_recovered", "workloads_rescheduled", "pod_ready"],
        "risk": "high",
        "rollback": "Stops evictions and uncordons; already migrated Pods are reconciled by their controllers. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "evidence-runbook-node-pressure",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-pdb-rollout-deadlock-recovery",
        "version": "1.0.0",
        "name": "PDB and Release Eviction Deadlock Recovery",
        "category": "availability",
        "summary": "Computes the minimal availability patch from replica counts, Ready/Available, PDB conditions, and eviction events, avoiding artificially enlarging the disruption surface. ",
        "symptoms": ["cannot evict pod", "disruption budget", "too many unavailable", "PDB deadlock"],
        "applies_to": ["PDB", "Deployment", "StatefulSet", "Pod"],
        "evidence_required": ["pdb_state", "workload_spec", "events"],
        "evidence_any_of": [["node_conditions", "recent_changes"]],
        "diagnostic_steps": [
            "Computes desired/ready/available, replica redundancy, and the current PDB allowed disruptions. ",
            "Uses only the recommended_max_unavailable computed from evidence; applying a fixed percentage is forbidden. ",
            "After the modification is approved, completes one eviction or rollout, then restores the original PDB and verifies available replicas. ",
        ],
        "allowed_actions": ["patch_pdb"],
        "success_criteria": ["eviction_allowed", "rollout_complete", "replica_budget_safe"],
        "risk": "high",
        "rollback": "Restores the pre-change PDB snapshot. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "evidence-runbook-pdb-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-config-reference-recovery",
        "version": "1.0.0",
        "name": "ConfigMap/Secret Configuration Reference Recovery",
        "category": "configuration",
        "summary": "Handles missing ConfigMap/Secret references in Workloads, wrong key names, or post-release configuration drift; creates or patches resources only from approved content. ",
        "symptoms": ["configmap not found", "secret not found", "couldn't find key", "CreateContainerConfigError", "configuration reference", "runtime-config"],
        "applies_to": ["Pod", "Deployment", "StatefulSet", "DaemonSet", "ConfigMap", "Secret"],
        "evidence_required": ["events", "workload_spec", "recent_changes"],
        "diagnostic_steps": [
            "Confirms the missing object, key name, namespace, and recent release differences from Events and the Workload template. ",
            "Secrets are decoded and validated only server-side; the model, logs, Skills, and audit receive only desensitized evidence such as field names and lengths. ",
            "Shows the full object diff, source, rollback, and republish impact; creates or patches only after operator confirmation. ",
        ],
        "allowed_actions": ["create_configmap", "apply_manifest", "patch_resource"],
        "success_criteria": ["config_ref_exists", "rollout_complete", "pod_ready", "events_no_new_backoff"],
        "risk": "high",
        "rollback": "Restores the pre-approval ConfigMap/Secret and Workload revision; sensitive values never enter rollback logs. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "evidence-runbook-config-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-service-endpoint-flow",
        "version": "1.0.0",
        "name": "Service/Endpoint Traffic Blackhole Investigation",
        "category": "network",
        "summary": "Investigates Service selectors, EndpointSlices, DNS, NetworkPolicy, Ingress/Gateway, and Kafka/ELK data flows. ",
        "symptoms": ["no endpoints", "503 service unavailable", "connection refused", "i/o timeout", "dns"],
        "applies_to": ["Service", "Ingress", "Gateway", "Deployment", "Kafka"],
        "evidence_required": ["service_endpoints", "dns", "network_policy", "dependency_topology", "traffic_baseline"],
        "diagnostic_steps": [
            "Checks whether the Service selector and Workload labels can match Ready Pods. ",
            "Verifies EndpointSlices, DNS resolution, NetworkPolicy, and upstream call paths. ",
            "Uses CMDB data flows to determine whether Kafka/ELK or cross-cluster links amplify the impact. ",
        ],
        "allowed_actions": ["patch_service", "patch_workload", "restart"],
        "success_criteria": ["endpoint_ready", "dependency_reachable", "error_rate_recovered"],
        "risk": "high",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "evidence-runbook-service-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-dns-cni-recovery",
        "version": "1.0.0",
        "name": "DNS, CNI, and Pod Sandbox Recovery",
        "category": "network",
        "summary": "Handles DNS resolution, CoreDNS, CNI initialization, and FailedCreatePodSandBox; prioritizes distinguishing cluster-level faults from single-Pod transient faults. ",
        "symptoms": ["FailedCreatePodSandBox", "network plugin", "CNI failed", "DNS timeout", "no such host", "CoreDNS"],
        "applies_to": ["Pod", "Node", "DaemonSet", "Service"],
        "evidence_required": ["events", "node_conditions"],
        "evidence_any_of": [["dns", "cni_events", "current_logs"]],
        "diagnostic_steps": [
            "Verifies same-node and cross-node DNS, Service IPs, and external domains to determine whether CoreDNS, CNI, or NetworkPolicy is responsible. ",
            "If the template shows no blocking issue and only one controller Pod has a sandbox anomaly, rebuilding that Pod may be approved; cluster-level CNI faults get no blind restarts. ",
            "Verifies Pod Sandbox Ready, DNS resolution, Service connectivity, and new Events. ",
        ],
        "allowed_actions": ["recreate_pod", "restart", "patch_workload", "patch_resource"],
        "success_criteria": ["dns_resolves", "pod_sandbox_ready", "pod_ready", "dependency_reachable"],
        "risk": "high",
        "rollback": "Rebuilt Pods are reconciled by their controllers; configuration changes restore the API snapshot. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "runtime_handler": "evidence-runbook-dns-cni-recovery",
        "execution_model": "executable_builtin_skill",
        "continuation_capable": True,
    },
    {
        "id": "skill-scheduling-admission-recovery",
        "version": "1.0.0",
        "name": "Scheduling Constraints, Quota, and Admission Recovery",
        "category": "scheduling",
        "summary": "Handles FailedScheduling, insufficient resources, taint/affinity/topology, ResourceQuota, LimitRange, and admission rejections, and computes plans based on live nodes and quotas. ",
        "symptoms": ["FailedScheduling", "Insufficient cpu", "Insufficient memory", "untolerated taint", "node affinity", "exceeded quota", "LimitRange"],
        "applies_to": ["Pod", "Deployment", "StatefulSet", "DaemonSet", "Namespace", "ResourceQuota"],
        "evidence_required": ["events", "scheduler_constraints", "workload_spec"],
        "evidence_any_of": [["node_capacity", "quota", "node_labels"]],
        "diagnostic_steps": [
            "First rules out unbound PVCs, then computes the intersection of requests with schedulable node capacity, taints/tolerations, affinity, and topology. ",
            "Quota scenarios show used/hard limits and target requests; resources must not be blindly reduced or security constraints deleted just to make scheduling succeed. ",
            "A patch is allowed only when live evidence yields a satisfiable node set and a minimal patch; Scheduled/Ready is verified afterwards. ",
        ],
        "allowed_actions": ["patch_workload", "patch_resource", "scale_out"],
        "success_criteria": ["admission_allowed", "pod_scheduled", "constraint_satisfied", "pod_ready"],
        "risk": "high",
        "rollback": "Restores pre-change snapshots of the Workload, Quota, or scheduling constraints. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
    },
    {
        "id": "skill-certificate-webhook-recovery",
        "version": "1.0.0",
        "name": "Certificate, Webhook, and TLS Trust Recovery",
        "category": "security",
        "summary": "Handles x509 expiration, TLS handshakes, unreachable Validating/MutatingWebhooks, and CA bundle drift; certificate material must come from the approved Secret/PKI process. ",
        "symptoms": ["x509", "certificate has expired", "TLS handshake", "failed calling webhook", "caBundle", "certificate signed by unknown authority"],
        "applies_to": ["Pod", "Service", "Secret", "ValidatingWebhookConfiguration", "MutatingWebhookConfiguration"],
        "evidence_required": ["events", "certificate_chain", "webhook_status"],
        "evidence_any_of": [["current_logs", "service_endpoints", "recent_changes"]],
        "diagnostic_steps": [
            "Checks the certificate subject, SAN, issuer, notBefore/notAfter, Secret resourceVersion, and webhook Service Endpoint. ",
            "Distinguishes certificate expiration, CA bundle drift, clock skew, and backend Services without Endpoints; the model must never generate private keys. ",
            "Applies only approved objects provided by the PKI/Secret management process or rolls back to a genuinely stable snapshot, then verifies TLS and webhook calls. ",
        ],
        "allowed_actions": ["apply_manifest", "patch_resource", "rollback_workload", "restart"],
        "success_criteria": ["tls_handshake_ok", "webhook_available", "endpoint_ready", "error_rate_recovered"],
        "risk": "high",
        "rollback": "Restores the original Secret, CA bundle, Webhook configuration, or Workload revision. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
    },
    {
        "id": "skill-database-performance-rca",
        "name": "Database Performance and Connection Exhaustion Root Cause Analysis",
        "category": "database",
        "summary": "Evidence-based diagnosis for database connection exhaustion, slow SQL, lock waits, replication lag, disk capacity, and backup anomalies. ",
        "symptoms": ["too many connections", "slow query", "lock wait", "deadlock", "replication lag", "tablespace full", "connection pool exhausted"],
        "applies_to": ["Database", "MySQL", "PostgreSQL", "Oracle", "Redis", "MongoDB", "Elasticsearch"],
        "evidence_required": ["db_connectivity", "db_slow_queries", "db_locks", "db_replication", "db_capacity", "db_backup_status", "dependency_topology"],
        "diagnostic_steps": [
            "Confirms the instance role, connection state, error logs, backup status, and recent changes, ruling out network or Credentials issues first. ",
            "Triages Root Causes by connection count, slow SQL, lock waits, long transactions, replication lag, tablespaces, and disk usage. ",
            "Uses the CMDB to determine which applications are affected by the database issue, and explains the risks of session, parameter, capacity expansion, or switchover actions before execution. ",
        ],
        "allowed_actions": ["db_kill_session", "db_expand_storage", "db_failover", "db_apply_parameter", "db_restart_instance"],
        "success_criteria": ["db_connection_recovered", "db_replication_caught_up", "db_slow_query_reduced", "db_backup_healthy", "business_probe_ok"],
        "risk": "high",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
    },
    {
        "id": "skill-vm-system-recovery",
        "name": "VM System-Level Fault Recovery",
        "category": "virtual_machine",
        "summary": "Handles unreachable VMs, critical service anomalies, full disks, CPU/memory/IO pressure, system log errors, and security baseline drift. ",
        "symptoms": ["host unreachable", "service down", "disk full", "cpu high", "memory high", "iowait", "systemd failed", "filesystem readonly"],
        "applies_to": ["VirtualMachine", "VM", "LinuxHost", "WindowsHost", "ECS", "OpenStackInstance", "VMwareVM"],
        "evidence_required": ["vm_agent_status", "vm_system_metrics", "vm_service_status", "vm_disk_usage", "vm_system_logs", "vm_snapshot_state", "dependency_topology"],
        "diagnostic_steps": [
            "First confirms the Agent, network, console, recent changes, and business redundancy, distinguishing host unreachability from service unavailability. ",
            "Checks CPU, memory, disk, IO, file handles, system logs, and critical service status to locate the minimal recovery action. ",
            "Prioritizes service-level recovery and disk expansion; a full-machine restart must present business impact, snapshot status, and rollback/takeover plans. ",
        ],
        "allowed_actions": ["vm_restart_service", "vm_expand_disk", "vm_snapshot", "vm_run_approved_script", "vm_reboot"],
        "success_criteria": ["vm_agent_online", "vm_service_active", "vm_disk_pressure_relieved", "vm_probe_healthy", "business_probe_ok"],
        "risk": "high",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
    },
    {
        "id": "skill-network-connectivity-recovery",
        "name": "Network Connectivity and Path Recovery",
        "category": "network",
        "summary": "Handles business unreachability caused by link failures, packet loss/latency, routing anomalies, DNS, load balancer members, and ACL/security policies. ",
        "symptoms": ["network unreachable", "connection timeout", "packet loss", "latency spike", "route missing", "dns failure", "upstream unhealthy", "acl deny", "link down", "network unreachable"],
        "applies_to": ["NetworkDomain", "NetworkDevice", "Interface", "Route", "DNSRecord", "LoadBalancer", "NetworkPolicy", "SecurityPolicy"],
        "evidence_required": ["network_topology", "network_interface_state", "network_latency", "network_packet_loss", "network_routing", "network_recent_changes", "dependency_topology"],
        "evidence_any_of": [["network_dns", "network_load_balancer", "network_acl_policy"]],
        "diagnostic_steps": [
            "Builds a bidirectional path from the business source to the target, checking interface/link status, latency, packet loss, route next hops, and recent changes, avoiding judging application timeouts directly as network faults. ",
            "Triages Root Causes across DNS, load balancer members, route convergence, ACL/security policies, and physical/virtual links, closing the evidence with hit counters or active probing. ",
            "Computes affected subnets, businesses, redundant paths, and rollback conditions, generating only typed minimal changes; device commands are generated and executed by the approved network Executor. ",
        ],
        "allowed_actions": ["network_apply_policy", "network_switch_route", "network_update_load_balancer", "network_restore_interface"],
        "success_criteria": ["network_path_reachable", "network_link_quality_recovered", "network_policy_effective", "network_dns_load_balancer_healthy", "business_probe_ok"],
        "risk": "high",
        "rollback": "Restores the pre-change configuration snapshot recorded by the network Executor, then re-verifies bidirectional paths, policy hits, and business probes. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
    },
    {
        "id": "skill-kubernetes-progressive-inspection",
        "name": "Kubernetes Progressive Health Inspection",
        "category": "inspection",
        "summary": "For delivery acceptance, pre-upgrade checks, scheduled inspections, and post-fault rechecks, loads evidence layer by layer across the six components of control plane, nodes, Workloads, network, storage, and GPU, and outputs traceable findings across the four dimensions of stability, performance, security, and cost. ",
        "symptoms": [
            "Kubernetes inspection", "cluster inspection", "pre-upgrade check", "delivery acceptance", "post-fault recheck",
            "control plane", "node health", "workload health", "GPU health", "capacity risk",
        ],
        "applies_to": ["Cluster", "Namespace", "Node", "Pod", "Deployment", "StatefulSet", "DaemonSet", "Service", "PVC", "PV"],
        "evidence_required": ["cluster_inventory", "control_plane_health", "node_conditions", "workload_inventory"],
        "evidence_any_of": [
            ["pod_metrics", "events"],
            ["service_endpoints", "storage_chain", "gpu_health"],
        ],
        "diagnostic_steps": [
            "First locks the cluster, namespace, time window, and inspection targets; reads only object inventories and health summaries instead of pulling full logs upfront. ",
            "Drills down by component across control plane, nodes, Workloads, network, storage, and GPU; each component is evaluated for stability, performance, security, and cost, and detailed evidence is loaded only for anomalous entities. ",
            "For each finding, saves the object, time, evidence source, severity, impact scope, and next steps; P0/P1 findings are routed to the best-matching recovery Skill, and the inspection Skill itself never modifies the cluster directly. ",
        ],
        "allowed_actions": [],
        "success_criteria": ["inspection_scope_complete", "evidence_fresh", "no_unresolved_critical_findings"],
        "risk": "low",
        "rollback": "Read-only Skills produce no rollback; if a subsequent recovery Skill generates changes, that Skill's own approval and rollback contract applies. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "execution_ready": False,
        "skill_type": "inspection",
        "dimensions": ["stability", "performance", "security", "cost"],
        "progressive_evidence": [
            {
                "stage": "scope",
                "evidence": ["cluster_inventory", "control_plane_health"],
                "stop_when": "Stops and reports the ingestion problem when the target scope cannot be confirmed or data timestamps are stale. ",
            },
            {
                "stage": "component_scan",
                "evidence": ["node_conditions", "workload_inventory", "events", "pod_metrics"],
                "stop_when": "Keeps summaries for healthy entities; continues deep dives only into anomalous components. ",
            },
            {
                "stage": "domain_deep_dive",
                "evidence": ["service_endpoints", "storage_chain", "gpu_health", "dependency_topology"],
                "optional": True,
                "stop_when": "When direct evidence has already closed the local Root Cause, topology and cross-domain probes are not treated as prerequisites for repair. ",
            },
        ],
    },
    {
        "id": "skill-kubernetes-node-inspection",
        "name": "Kubernetes Node Health Inspection",
        "category": "inspection",
        "summary": "Performs read-only inspection of Kubernetes node CPU, load, memory, disk, inode, network, file handles, NTP, TCP retransmission, kernel, and OOM signals, and correlates node conditions with affected Pods. ",
        "symptoms": [
            "NodeNotReady", "DiskPressure", "MemoryPressure", "PIDPressure", "node inspection",
            "node inspection", "load high", "inode full", "tcp retransmit", "OOM",
        ],
        "applies_to": ["Cluster", "Node", "Pod", "DaemonSet"],
        "evidence_required": ["node_conditions", "node_capacity", "node_system_metrics"],
        "evidence_any_of": [["node_system_logs", "events"]],
        "diagnostic_steps": [
            "Reads Node Conditions, allocatable, resource requests, and system component status, distinguishing node unreachability, resource pressure, and single-Pod faults first. ",
            "Supplements CPU/load, memory, disk/inode, IO, network, FD, NTP, TCP retransmission, and OOM logs only for anomalous nodes; never runs unbounded commands against the whole cluster. ",
            "Correlates affected Workloads, PDBs, and alternative capacity; when isolation or eviction is needed, switches to the node recovery Skill and enters manual approval. ",
        ],
        "allowed_actions": [],
        "success_criteria": ["node_baseline_healthy", "evidence_fresh", "no_unresolved_critical_findings"],
        "risk": "low",
        "rollback": "Read-only Skills produce no rollback. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "execution_ready": False,
        "skill_type": "inspection",
        "dimensions": ["stability", "performance", "security", "cost"],
        "progressive_evidence": [
            {
                "stage": "node_summary",
                "evidence": ["node_conditions", "node_capacity"],
                "stop_when": "Keeps summaries when node status and resource watermarks are normal, without entering host-level deep dives. ",
            },
            {
                "stage": "node_deep_dive",
                "evidence": ["node_system_metrics", "node_system_logs", "events"],
                "stop_when": "After locking onto a single resource or system fault, enters the corresponding recovery Skill. ",
            },
        ],
    },
    {
        "id": "skill-database-progressive-inspection",
        "name": "Database Progressive Read-Only Inspection",
        "category": "inspection",
        "summary": "Checks each instance's database running state, configuration, high availability, backups, capacity, performance, and events, loading slow-query, error log, lock, and replication evidence on demand; inspection is read-only and recovery actions are left to the database recovery Skill. ",
        "symptoms": [
            "database inspection", "database inspection", "backup anomaly", "replication lag", "slow query inspection",
            "connection count risk", "capacity inspection", "high availability check",
        ],
        "applies_to": ["Database", "MySQL", "PostgreSQL", "Oracle", "Redis", "MongoDB", "Elasticsearch"],
        "evidence_required": ["db_connectivity", "db_capacity", "db_backup_status"],
        "evidence_any_of": [["db_slow_queries", "db_locks", "db_replication"]],
        "diagnostic_steps": [
            "Confirms instance scope, roles, running state, configuration baseline, high availability, and recent backups; only anomalous instances proceed to the next layer. ",
            "Gathers evidence in branches covering connections, slow queries, lock waits, replication, tablespaces/WAL/binlog, and error logs, preserving the real time window and object evidence. ",
            "Outputs risks, affected applications, recovery criteria, and recommended recovery Skills; during inspection, never terminates sessions, never changes parameters, and never performs primary/standby switchover. ",
        ],
        "allowed_actions": [],
        "success_criteria": ["inspection_scope_complete", "evidence_fresh", "no_unresolved_critical_findings"],
        "risk": "low",
        "rollback": "Read-only Skills produce no rollback. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "execution_ready": False,
        "skill_type": "inspection",
        "dimensions": ["availability", "performance", "capacity", "recoverability"],
        "progressive_evidence": [
            {
                "stage": "instance_baseline",
                "evidence": ["db_connectivity", "db_capacity", "db_backup_status"],
                "stop_when": "Skips high-cost audit or slow logs when the instance baseline is healthy and there are no events. ",
            },
            {
                "stage": "database_deep_dive",
                "evidence": ["db_slow_queries", "db_locks", "db_replication", "dependency_topology"],
                "optional": True,
                "stop_when": "Stops expanding queries once the Root Cause and impact scope are closed. ",
            },
        ],
    },
    {
        "id": "skill-observability-collector-recovery",
        "name": "Observability Collection Pipeline Diagnosis",
        "category": "observability",
        "summary": "Diagnoses the complete data pipeline of Kubernetes logs, metrics, traces, events, and eBPF flows from collectors to Loki, Prometheus, Tempo, and CMDB/topology, covering no data, delay, duplication, parsing, permission, and target mapping errors. ",
        "symptoms": [
            "no logs", "no metrics", "no traces", "telemetry missing", "collector delay",
            "collection delay", "duplicate collection", "Beyla pod healthy but no eBPF", "eBPF topology missing",
            "topology has no traffic", "permission error",
        ],
        "applies_to": ["Cluster", "Namespace", "Pod", "DaemonSet", "Deployment", "Service", "Kafka"],
        "evidence_required": ["collector_status", "telemetry_pipeline", "data_freshness"],
        "evidence_any_of": [["current_logs", "events"], ["ebpf_flows", "dependency_topology"]],
        "diagnostic_steps": [
            "Backtracks from the target data gap along source -> collector -> transport -> store -> query -> topology, recording the last success time and error receipt at every hop. ",
            "Verifies collection selectors, namespace/labels, RBAC, endpoints, TLS, parsing rules, timestamps, and target tenants; a Running Beyla Pod is not equivalent to eBPF flows having been produced and queried. ",
            "First validates the correction direction with read-only queries; if a DaemonSet, ConfigMap, or collection rule needs to change, hands off to the best-matching configuration/Workload Skill to generate a precise diff for manual approval, and verifies new-data arrival delay after the change. ",
        ],
        "allowed_actions": [],
        "success_criteria": ["telemetry_fresh", "topology_edges_observed", "query_validated"],
        "risk": "low",
        "rollback": "Read-only diagnosis produces no rollback; collection configuration changes must restore the original ConfigMap/DaemonSet snapshot. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "execution_ready": False,
        "skill_type": "ingestion",
        "dimensions": ["availability", "freshness", "completeness", "correctness"],
        "progressive_evidence": [
            {
                "stage": "pipeline_liveness",
                "evidence": ["collector_status", "data_freshness"],
                "stop_when": "When a collector is not running or lacks permissions, fixes that hop first instead of continuing to guess about the storage and query layers. ",
            },
            {
                "stage": "pipeline_delivery",
                "evidence": ["telemetry_pipeline", "current_logs", "events"],
                "stop_when": "After locating the first failed hop, generates the prerequisite repair evidence around that hop. ",
            },
            {
                "stage": "flow_visibility",
                "evidence": ["ebpf_flows", "dependency_topology", "query_validation"],
                "optional": True,
                "stop_when": "Completes acceptance after confirming that flows are ingested and topology mappings are visible. ",
            },
        ],
    },
    {
        "id": "skill-observability-query-generation",
        "name": "Observability Query Generation and Validation",
        "category": "observability",
        "summary": "Generates or repairs PromQL, LogQL, TraceQL, and Kubernetes selectors from metric/log schemas, labels, samples, existing queries, and error receipts, first running read-only syntax and result validation. ",
        "symptoms": [
            "PromQL", "LogQL", "TraceQL", "query error", "query generation", "empty query result",
            "label mismatch", "parse error", "log retrieval", "metric query",
        ],
        "applies_to": ["Cluster", "Namespace", "Pod", "Service", "Prometheus", "Loki", "Tempo"],
        "evidence_required": ["query_schema", "query_validation"],
        "evidence_any_of": [["sample_records", "query_error"]],
        "diagnostic_steps": [
            "Reads real schemas, indexes/labels, samples, and time ranges, choosing the correct query language and data source first. ",
            "Generates a minimal query with syntax validation, then executes over a small window; for empty results, distinguishes genuinely no data, label mismatch, timestamp/timezone issues, and collection pipeline faults. ",
            "Passes only validated queries to downstream RCA; query results cannot directly authorize infrastructure changes. ",
        ],
        "allowed_actions": [],
        "success_criteria": ["query_validated", "evidence_fresh"],
        "risk": "low",
        "rollback": "Read-only queries produce no rollback. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "execution_ready": False,
        "skill_type": "analysis",
        "selection_role": "supporting",
        "dimensions": ["syntax", "schema", "result", "freshness"],
        "progressive_evidence": [
            {
                "stage": "query_context",
                "evidence": ["query_schema", "sample_records", "query_error"],
                "stop_when": "Never generates speculative queries when the data source or schema is unclear. ",
            },
            {
                "stage": "query_verify",
                "evidence": ["query_validation", "data_freshness"],
                "stop_when": "Expands the time range only after syntax and small-window results pass. ",
            },
        ],
    },
    {
        "id": "skill-topology-data-modeling",
        "name": "Observability Topology Data Modeling",
        "category": "topology",
        "summary": "Unifies hosts, clusters, Namespaces, Workloads, Pods, Services, storage, and external dependencies into entity relationships, fusing Kubernetes objects, CMDB, traces, and eBPF flows, and validates mapping, direction, time freshness, and impact scope. ",
        "symptoms": [
            "topology missing", "topology incomplete", "eBPF not showing", "dependency missing", "entity mapping",
            "service relation error", "impact scope inaccurate", "CMDB topology", "Beyla flow",
        ],
        "applies_to": ["Cluster", "Namespace", "Node", "Pod", "Deployment", "StatefulSet", "DaemonSet", "Service", "Database", "Kafka"],
        "evidence_required": ["entity_inventory", "topology_model"],
        "evidence_any_of": [["ebpf_flows", "dependency_topology"], ["service_endpoints", "trace_relationships"]],
        "diagnostic_steps": [
            "First builds stable entity keys: cluster, namespace, kind, name, UID, and time range; merging objects by collision-prone display names alone is forbidden. ",
            "Builds edges in layers from declared relations, Service/Endpoints, trace calls, and real eBPF traffic, preserving source_system, observed, direction, ports, first/last observation times, and evidence. ",
            "Validates orphan nodes, duplicate edges, cross-cluster mappings, and data freshness; only genuinely observed edges enter impact reasoning, and static inference must be clearly marked. ",
        ],
        "allowed_actions": [],
        "success_criteria": ["data_model_consistent", "topology_edges_observed", "evidence_fresh"],
        "risk": "low",
        "rollback": "Read-only modeling does not modify business resources; runtime model writes must keep the previous version and stay recoverable. ",
        "owner": "OpsForge",
        "enabled": True,
        "builtin": True,
        "execution_ready": False,
        "skill_type": "modeling",
        "dimensions": ["identity", "relationship", "freshness", "provenance"],
        "progressive_evidence": [
            {
                "stage": "entity_identity",
                "evidence": ["entity_inventory", "service_endpoints"],
                "stop_when": "Fixes the mapping first when entity keys are not unique or namespace/cluster is missing. ",
            },
            {
                "stage": "relationship_fusion",
                "evidence": ["topology_model", "trace_relationships", "ebpf_flows", "dependency_topology"],
                "stop_when": "Enters impact analysis only after every key edge has source, direction, and time evidence. ",
            },
        ],
    },
]


SKILL_OPTION_CATALOG: dict[str, list[dict[str, str]]] = {
    "applies_to": [
        {"id": "Cluster", "label": "Kubernetes cluster", "description": "Cluster-level inspection; control plane, node, network, storage, and data ingestion scope. "},
        {"id": "Namespace", "label": "Namespace", "description": "Namespace-level Workload, quota, policy, log, and dependency scope. "},
        {"id": "Pod", "label": "Pod", "description": "A single running instance; suits log, restart, mount, probe, and scheduling issues. "},
        {"id": "Deployment", "label": "Deployment", "description": "Stateless application Workload; suits template, image, replica, and rolling release issues. "},
        {"id": "StatefulSet", "label": "StatefulSet", "description": "Stateful Workload; pay extra attention to ordering, stable identity, and persistent volumes. "},
        {"id": "DaemonSet", "label": "DaemonSet", "description": "Node-level Workload, commonly used for logging, network, storage, and security components. "},
        {"id": "Job", "label": "Job", "description": "One-shot task; Succeeded is a normal completion and should not be treated as a running Pod risk. "},
        {"id": "CronJob", "label": "CronJob", "description": "Scheduled task; focuses on scheduling, concurrency policy, historical Jobs, and execution deadlines. "},
        {"id": "Service", "label": "Service", "description": "Service discovery and traffic entry; suits selector, port, and Endpoint issues. "},
        {"id": "Ingress", "label": "Ingress / Gateway", "description": "External traffic entry; suits routing, certificate, backend service, and gateway policy issues. "},
        {"id": "HPA", "label": "HPA", "description": "Autoscaling object; suits missing metrics, upper/lower bounds, and scaling failure issues. "},
        {"id": "PDB", "label": "PDB", "description": "Disruption budget; suits eviction failures, release blocking, and available replica constraint issues. "},
        {"id": "PVC", "label": "PVC", "description": "Namespace-level storage claim; suits Pending, expansion, and binding issues. "},
        {"id": "PV", "label": "PV", "description": "Cluster-level persistent volume; suits static provisioning, reclaim policy, and backend path issues. "},
        {"id": "Node", "label": "Node", "description": "Cluster node; suits pressure, NotReady, cordoning, and rescheduling issues. "},
        {"id": "ConfigMap", "label": "ConfigMap", "description": "Non-sensitive configuration object; suits missing references and template recovery. "},
        {"id": "ServiceAccount", "label": "ServiceAccount", "description": "Workload identity; suits image pull secrets and least-privilege issues. "},
        {"id": "Kafka", "label": "Kafka / middleware", "description": "Cross-cluster data flow dependency; suits backlog, connectivity, and upstream/downstream impact analysis. "},
        {"id": "Database", "label": "database instance", "description": "Databases and caches such as MySQL, PostgreSQL, Oracle, Redis, MongoDB, and ES. "},
        {"id": "MySQL", "label": "MySQL", "description": "Connection exhaustion, slow SQL, lock waits, replication lag, tablespace, and parameter issues. "},
        {"id": "PostgreSQL", "label": "PostgreSQL", "description": "Connection, lock, vacuum, replication slot, WAL, table bloat, and parameter issues. "},
        {"id": "Oracle", "label": "Oracle", "description": "Session, lock, tablespace, archiving, Data Guard, and backup recovery issues. "},
        {"id": "Redis", "label": "Redis", "description": "Memory, slow commands, master-replica replication, Sentinel/Cluster, and hot key issues. "},
        {"id": "VirtualMachine", "label": "VM / host", "description": "Host objects such as VMware, OpenStack, ECS, and bare-metal Linux/Windows. "},
        {"id": "LinuxHost", "label": "Linux host", "description": "systemd service, disk, IO, network, kernel, and security baseline issues. "},
        {"id": "WindowsHost", "label": "Windows host", "description": "Windows service, event log, disk, patch, and domain controller related issues. "},
        {"id": "StorageArray", "label": "enterprise storage", "description": "Generic CSI Storage, Virtualization Platform, SAN/NAS, Ceph, and NFS backends. "},
        {"id": "CloudResource", "label": "cloud resource", "description": "Cloud hosts, disks, networks, and security groups on Alibaba Cloud, generic cloud, private cloud, and more. "},
        {"id": "NetworkDomain", "label": "network domain", "description": "Network devices, links, routing, DNS, load balancing, ACLs, and security policies. "},
    ],
    "evidence_required": [
        {"id": "current_logs", "label": "Current logs", "description": "Reads the container's current logs to identify ongoing errors. "},
        {"id": "previous_logs", "label": "Previous container logs", "description": "Read first in CrashLoop scenarios to locate errors from before the container's last exit. "},
        {"id": "events", "label": "Kubernetes Events", "description": "Confirms the timeline of scheduling, mount, image pull, probe, and admission failures. "},
        {"id": "last_state", "label": "Container exit status", "description": "Reads the exit code, reason, signal, and finish time. "},
        {"id": "workload_spec", "label": "Workload configuration", "description": "Reads images, probes, resources, volumes, environment variables, and security contexts. "},
        {"id": "recent_changes", "label": "Recent changes", "description": "Cross-checks revision, image, and configuration changes to determine whether this is a release regression. "},
        {"id": "pod_metrics", "label": "Pod metrics", "description": "Reads CPU, memory, throttling, and restart trends. "},
        {"id": "node_conditions", "label": "Node status", "description": "Reads Ready, DiskPressure, MemoryPressure, PIDPressure. "},
        {"id": "node_capacity", "label": "Node capacity", "description": "Checks allocatable CPU, memory, Pod count, and resource fragmentation. "},
        {"id": "scheduler_constraints", "label": "Scheduling constraints", "description": "Checks affinity, taints, tolerations, topology spread, and nodeSelector. "},
        {"id": "quota", "label": "Quota / LimitRange", "description": "Checks namespace quotas and admission limits. "},
        {"id": "hpa", "label": "HPA status", "description": "Checks metrics, current/desired replicas, and scaling conditions. "},
        {"id": "service_endpoints", "label": "Service / Endpoint", "description": "Confirms whether the selector matches Ready Pods and the ports are consistent. "},
        {"id": "dns", "label": "DNS evidence", "description": "Verifies Service domain resolution and CoreDNS status. "},
        {"id": "network_policy", "label": "Network policy", "description": "Checks whether NetworkPolicy, CNI, or service mesh routing blocks traffic. "},
        {"id": "dependency_topology", "label": "Dependency topology", "description": "Reads the CMDB, call chains, and cross-cluster middleware data flows. "},
        {"id": "traffic_baseline", "label": "Traffic baseline", "description": "Compares normal traffic, error rates, latency, and retries. "},
        {"id": "storage_chain", "label": "PVC/PV storage chain", "description": "Checks along Pod volume, PVC, PV, StorageClass, and CSI. "},
        {"id": "storage_class", "label": "StorageClass", "description": "Checks dynamic provisioning, expansion support, binding modes, and the provisioner. "},
        {"id": "csi_status", "label": "CSI status", "description": "Checks the CSI controller/node components and their events. "},
        {"id": "image_pull_secrets", "label": "Image pull credentials", "description": "Checks only Secret references and ServiceAccount bindings; never reads plaintext. "},
        {"id": "registry_connectivity", "label": "Image registry connectivity", "description": "Checks registry DNS, TLS, authentication, and whether the image exists. "},
        {"id": "pod_security_context", "label": "Security context", "description": "Checks runAsUser, fsGroup, read-only root filesystem, and capabilities. "},
        {"id": "pdb_state", "label": "PDB status", "description": "Checks disruptionsAllowed and unavailable replica limits. "},
        {"id": "certificate_chain", "label": "Certificate chain", "description": "Checks the validity period, issuance chain, and server names. "},
        {"id": "db_connectivity", "label": "Database connectivity", "description": "Checks instance address, port, role, read-only state, connection pool, and error log summaries. "},
        {"id": "db_slow_queries", "label": "Slow SQL", "description": "Reads slow SQL summaries, execution counts, durations, scanned rows, and index hit status. "},
        {"id": "db_locks", "label": "Lock wait / long transaction", "description": "Checks blocking chains, wait durations, session sources, and transaction states. "},
        {"id": "db_replication", "label": "Replication / primary-standby status", "description": "Checks master-replica lag, replication slots, Data Guard, Sentinel, or cluster replication status. "},
        {"id": "db_capacity", "label": "Database capacity", "description": "Checks tablespaces, disks, WAL/binlog, connection counts, and memory watermarks. "},
        {"id": "db_backup_status", "label": "Backup status", "description": "Confirms recent backups, recovery points, backup failures, and retention policies. "},
        {"id": "vm_agent_status", "label": "Host Agent status", "description": "Checks whether cloud/monitoring/bastion Agents are online and able to execute approved actions. "},
        {"id": "vm_system_metrics", "label": "Host system metrics", "description": "Checks CPU, memory, disk, IO, network, file handles, and process counts. "},
        {"id": "vm_service_status", "label": "System service status", "description": "Checks systemd/Windows Service status, restart counts, and failure logs. "},
        {"id": "vm_disk_usage", "label": "Host disk usage", "description": "Checks partitions, inodes, read-only filesystems, growth trends, and expandable space. "},
        {"id": "vm_system_logs", "label": "System logs", "description": "Reads syslog/journal/EventLog summaries without exporting sensitive content. "},
        {"id": "vm_snapshot_state", "label": "Snapshot / rollback point", "description": "Confirms whether snapshots, backups, or image rollback points are available. "},
        {"id": "network_topology", "label": "Network topology", "description": "Reads stable identifiers and relations for sources, destinations, devices, interfaces, links, and redundant paths. "},
        {"id": "network_interface_state", "label": "Interface / link status", "description": "Checks admin/oper status, error counters, VLANs, aggregation, and negotiation details. "},
        {"id": "network_latency", "label": "Network latency", "description": "Reads end-to-end and per-hop latency, jitter, and health baselines. "},
        {"id": "network_packet_loss", "label": "Network packet loss", "description": "Reads end-to-end and per-hop packet loss, retransmissions, and error counters. "},
        {"id": "network_routing", "label": "Route status", "description": "Reads routes, next hops, priorities, convergence status, and bidirectional paths. "},
        {"id": "network_dns", "label": "DNS status", "description": "Verifies authoritative resolution, the recursion chain, TTLs, returned records, and resolution time. "},
        {"id": "network_load_balancer", "label": "Load balancer status", "description": "Checks listeners, member pools, weights, health checks, and session distribution. "},
        {"id": "network_acl_policy", "label": "Network device policy / ACL", "description": "Reads network device ACLs, security policies, hit counters, and change diffs without exporting Credentials. "},
        {"id": "network_recent_changes", "label": "Recent network changes", "description": "Reads network configuration versions, change tickets, operators, and impact scope summaries. "},
        {"id": "cluster_inventory", "label": "Cluster entity inventory", "description": "Reads summaries of control plane, node, Namespace, Workload, Service, storage, and GPU entities. "},
        {"id": "control_plane_health", "label": "Control plane health", "description": "Checks availability and error events of the API Server, scheduler, controllers, and core system components. "},
        {"id": "workload_inventory", "label": "Workload inventory", "description": "Reads desired/available replicas, generation, anomalous Pods, and key template summaries for each Workload type. "},
        {"id": "gpu_health", "label": "GPU health", "description": "Checks GPU nodes, device plugins, allocatable devices, Xid/driver errors, and task usage. "},
        {"id": "node_system_metrics", "label": "Node system metrics", "description": "Checks CPU/load, memory, disk/inode, IO, network, FD, NTP, and TCP retransmission. "},
        {"id": "node_system_logs", "label": "Node system logs", "description": "Reads desensitized summaries of kernel, container runtime, kubelet, OOM, and filesystem errors. "},
        {"id": "collector_status", "label": "Collector status", "description": "Checks Pods, configuration, RBAC, and runtime errors of the log, metric, trace, event, or eBPF collector. "},
        {"id": "telemetry_pipeline", "label": "Telemetry data pipeline", "description": "Records the status and receipt of every hop along source, collector, transport, store, query, and topology. "},
        {"id": "data_freshness", "label": "Data freshness", "description": "Compares event time, collection time, ingestion time, and last successful query time. "},
        {"id": "query_schema", "label": "Query schema", "description": "Reads real metric, log, or trace fields, labels, indexes, and data source capabilities. "},
        {"id": "sample_records", "label": "Sample records", "description": "Reads small-window desensitized samples to confirm fields, labels, timestamps, and parsing results. "},
        {"id": "query_error", "label": "Query error receipt", "description": "Keeps the original desensitized receipts of query syntax, permission, timeout, label, or data source errors. "},
        {"id": "query_validation", "label": "Query validation", "description": "Runs read-only syntax and small-window result validation on the generated PromQL, LogQL, TraceQL, or selectors. "},
        {"id": "entity_inventory", "label": "Entity inventory and stable keys", "description": "Reads cluster, namespace, kind, name, UID, and external resource identifiers to avoid topology object collisions. "},
        {"id": "topology_model", "label": "Topology model", "description": "Reads entities, relations, directions, sources, ports, first/last observation times, and confidence. "},
        {"id": "ebpf_flows", "label": "eBPF traffic", "description": "Reads real traffic, directions, endpoints, and time windows from eBPF data sources such as Beyla/Hubble/CNI. "},
        {"id": "trace_relationships", "label": "Trace call relations", "description": "Reads service call edges, errors, latency, and target attributes from traces/spans. "},
    ],
    "success_criteria": [
        {"id": "pod_ready", "label": "Pod Ready", "description": "The target Pod passes readiness continuously and its status is stable. "},
        {"id": "rollout_complete", "label": "Release completed", "description": "Workload generation has converged and all desired replicas are available. "},
        {"id": "restart_count_stable", "label": "Restart count stable", "description": "The restart count stops growing within the observation window. "},
        {"id": "events_no_new_backoff", "label": "No new BackOff", "description": "No new BackOff/Failed events are produced within the observation window. "},
        {"id": "pvc_bound", "label": "PVC Bound", "description": "The PVC has bound a PV successfully, with capacity and access modes meeting requirements. "},
        {"id": "mount_events_absent", "label": "Mount errors gone", "description": "No more FailedMount/FailedAttachVolume occurs. "},
        {"id": "endpoint_ready", "label": "Endpoint recovered", "description": "Ready EndpointSlice addresses appear for the Service backends. "},
        {"id": "dependency_reachable", "label": "Dependencies reachable", "description": "DNS, connections, and application probes can all reach the critical dependencies. "},
        {"id": "error_rate_recovered", "label": "Error rate recovered", "description": "The error rate returns to the SLO or the pre-release baseline. "},
        {"id": "latency_recovered", "label": "Latency recovered", "description": "P95/P99 return to baseline or within the SLO threshold. "},
        {"id": "cpu_below_threshold", "label": "CPU subsided", "description": "CPU and throttling subside and stabilize within the observation window. "},
        {"id": "pod_scheduled", "label": "Pod scheduled", "description": "The Pod is bound to a healthy node and is no longer Pending. "},
        {"id": "node_condition_recovered", "label": "Node recovered", "description": "The node is Ready and pressure conditions return to False. "},
        {"id": "workloads_rescheduled", "label": "Workload migrated", "description": "The affected Workload has recovered on healthy nodes. "},
        {"id": "image_pulled", "label": "Image pull succeeded", "description": "The image has been pulled and no more ImagePullBackOff occurs. "},
        {"id": "config_ref_exists", "label": "Configuration reference recovered", "description": "The required ConfigMap/keys exist and are mounted correctly. "},
        {"id": "business_probe_ok", "label": "Business probe passed", "description": "Business health checks or critical interface verifications pass. "},
        {"id": "tls_handshake_ok", "label": "TLS recovered", "description": "Certificate chain and TLS handshake verification pass. "},
        {"id": "replica_budget_safe", "label": "Replica budget safe", "description": "Available replicas and PDB constraints satisfy the production safety range. "},
        {"id": "db_connection_recovered", "label": "Database connection recovered", "description": "Connection success rate, connection pool watermark, and error logs return to baseline. "},
        {"id": "db_replication_caught_up", "label": "Replication caught up", "description": "Replication lag returns within the threshold, with correct primary/standby roles and read-only states. "},
        {"id": "db_slow_query_reduced", "label": "Slow SQL subsided", "description": "Slow SQL counts, P95/P99 query durations, and lock waits drop noticeably. "},
        {"id": "db_backup_healthy", "label": "Backup healthy", "description": "The latest backup succeeds and the recovery point satisfies production policies. "},
        {"id": "vm_agent_online", "label": "Host Agent online", "description": "The monitoring/execution Agent is back online and can report status. "},
        {"id": "vm_service_active", "label": "Host service recovered", "description": "The target service is active/running, with ports and business probes passing. "},
        {"id": "vm_disk_pressure_relieved", "label": "Disk pressure cleared", "description": "Disk, inodes, read-only state, and growth trends return to the safe range. "},
        {"id": "vm_probe_healthy", "label": "Host probe healthy", "description": "ICMP/TCP/HTTP or Agent probes return to normal. "},
        {"id": "network_path_reachable", "label": "Network path recovered", "description": "The bidirectional path from source to target and the business ports stay continuously reachable. "},
        {"id": "network_link_quality_recovered", "label": "Link quality recovered", "description": "Latency, jitter, packet loss, and error counters return to baseline. "},
        {"id": "network_policy_effective", "label": "Network policy effective", "description": "Target traffic hits the expected ACL/security policies, and non-target traffic is not granted broader passage. "},
        {"id": "network_dns_load_balancer_healthy", "label": "DNS / load balancer healthy", "description": "Resolution, listeners, member pools, and health checks have all recovered. "},
        {"id": "inspection_scope_complete", "label": "Inspection scope complete", "description": "All components within the target scope have status summaries, and anomalous entities have been drilled into as needed. "},
        {"id": "evidence_fresh", "label": "Evidence time valid", "description": "Key evidence lies within the specified time window, and collection times and sources are traceable. "},
        {"id": "no_unresolved_critical_findings", "label": "No unhandled critical findings", "description": "All P0/P1 findings have entered an explicit recovery Skill, manual handling, or risk acceptance process. "},
        {"id": "node_baseline_healthy", "label": "Node baseline healthy", "description": "Node conditions, capacity, system metrics, and key logs return to the healthy baseline. "},
        {"id": "telemetry_fresh", "label": "Telemetry continuously arriving", "description": "Logs, metrics, traces, events, or flows keep being produced and stay queryable within the acceptance window. "},
        {"id": "query_validated", "label": "Query verified", "description": "Query syntax passes, small-window execution succeeds, and result fields and time ranges match expectations. "},
        {"id": "topology_edges_observed", "label": "Observed edges visible", "description": "Key eBPF/trace/Endpoint relations carry source and time evidence and are visible in the topology. "},
        {"id": "data_model_consistent", "label": "Data model consistent", "description": "Entity keys are unique, and key relations have no erroneous cross-cluster merges, orphans, or duplicate edges. "},
    ],
    "script_triggers": [
        {"id": "symptom_matched", "label": "symptom exact match", "description": "Alerts, logs, or events match the symptom keywords configured on the Skill. "},
        {"id": "required_evidence_collected", "label": "required evidence complete", "description": "All required evidence selected by this Skill must be collected first. "},
        {"id": "root_cause_confirmed", "label": "root cause confirmed", "description": "Evidence scores reach the confirmation threshold; triggering on user description alone is not allowed. "},
        {"id": "severity_p0_p1", "label": "P0/P1 only", "description": "Entering script candidates is allowed only for high-severity faults. "},
        {"id": "repeated_failure", "label": "trigger after repeated failures", "description": "The same target fails repeatedly within the observation window, or the fallback strategy still has not recovered. "},
        {"id": "target_in_scope", "label": "target within authorized scope", "description": "The target cluster, Namespace, and resource types must be within the authorized scope. "},
        {"id": "dry_run_passed", "label": "dry run passed", "description": "Execution is allowed only after the script or equivalent change passes safety checks in a Dry Run. "},
        {"id": "manual_confirmation", "label": "human confirmation required", "description": "An operator reviews the evidence, impact scope, and parameters, then clicks to confirm. "},
    ],
}


def skill_option_catalog() -> dict[str, list[dict[str, str]]]:
    return deepcopy(SKILL_OPTION_CATALOG)


def approved_script_catalog() -> list[dict[str, Any]]:
    """Reads the enterprise-approved script directory injected via ConfigMap; does not accept script bodies. """
    try:
        raw = json.loads(os.getenv("OPS_APPROVED_SCRIPTS_JSON", "[]") or "[]")
    except json.JSONDecodeError:
        return []
    items = raw if isinstance(raw, list) else []
    approved = []
    for item in items:
        if not isinstance(item, dict) or not str(item.get("id") or "").strip():
            continue
        approved.append({
            "id": str(item["id"]).strip(),
            "name": str(item.get("name") or item["id"]).strip(),
            "description": _clip(item.get("description") or "", 800),
            "risk": str(item.get("risk") or "high").lower(),
            "runner": str(item.get("runner") or "enterprise-script-runner").strip(),
            "allowed_targets": [str(x).strip() for x in item.get("allowed_targets") or [] if str(x).strip()],
            "required_evidence": [str(x).strip() for x in item.get("required_evidence") or [] if str(x).strip()],
            "enabled": bool(item.get("enabled", True)),
            "lifecycle": str(item.get("lifecycle") or ("published" if item.get("enabled", True) else "candidate")),
        })
    return approved


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tokenize(value: Any) -> set[str]:
    text = json.dumps(value, ensure_ascii=False, default=str).lower() if not isinstance(value, str) else value.lower()
    return {item for item in re.split(r"[^a-z0-9\u4e00-\u9fff._/-]+", text) if len(item) >= 2}


def _clip(value: Any, limit: int = 2200) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text[:limit]


def _confidence(value: Any, default: float = 0.5) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return default


def _skill_routing_hints(payload: dict[str, Any]) -> tuple[str, list[str]]:
    diagnosis = payload.get("diagnosis") if isinstance(payload.get("diagnosis"), dict) else {}
    routing = diagnosis.get("skill_routing") if isinstance(diagnosis.get("skill_routing"), dict) else {}
    explicit = payload.get("_router_hints") if isinstance(payload.get("_router_hints"), dict) else {}
    primary = str(
        explicit.get("primary_skill_id")
        or routing.get("primary_skill_id")
        or diagnosis.get("selected_skill_id")
        or ""
    ).strip()
    secondary = [
        str(item).strip()
        for item in (
            explicit.get("secondary_skill_ids")
            or routing.get("secondary_skill_ids")
            or diagnosis.get("secondary_skill_ids")
            or []
        )
        if str(item).strip()
    ]
    return primary, secondary


def _root_cause_candidates(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract model/engine hypotheses without depending on one response shape."""
    diagnosis = payload.get("diagnosis") if isinstance(payload.get("diagnosis"), dict) else {}
    plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else {}
    planning = plan.get("planning") if isinstance(plan.get("planning"), dict) else {}
    candidate_groups = [
        diagnosis.get("root_cause_candidates"),
        diagnosis.get("candidate_root_causes"),
        diagnosis.get("root_cause_hypotheses"),
        planning.get("candidate_root_causes"),
        planning.get("root_cause_candidates"),
        plan.get("candidate_root_causes"),
        plan.get("root_cause_candidates"),
    ]
    normalized: list[dict[str, Any]] = []
    for group in candidate_groups:
        if not isinstance(group, list):
            continue
        for index, raw in enumerate(group):
            if isinstance(raw, dict):
                text = " ".join(
                    str(raw.get(key) or "")
                    for key in (
                        "id",
                        "hypothesis",
                        "root_cause",
                        "title",
                        "summary",
                        "supporting_evidence",
                        "matched_evidence",
                        "required_next_evidence",
                    )
                ).strip()
                confidence = _confidence(
                    raw.get("confidence", raw.get("probability", raw.get("score"))),
                    max(0.25, 0.75 - index * 0.12),
                )
            else:
                text = str(raw).strip()
                confidence = max(0.25, 0.75 - index * 0.12)
            if text:
                normalized.append({"text": text, "confidence": confidence, "rank": index + 1})
        if normalized:
            break
    if not normalized:
        root_cause = str(diagnosis.get("root_cause") or plan.get("root_cause") or "").strip()
        if root_cause:
            normalized.append({
                "text": root_cause,
                "confidence": _confidence(diagnosis.get("confidence"), 0.55),
                "rank": 1,
            })
    return normalized[:8]


def _collected_evidence_ids(payload: dict[str, Any]) -> set[str]:
    """Create coarse evidence features for ranking; execution validates them again."""
    evidence = payload.get("evidence") if isinstance(payload.get("evidence"), dict) else {}
    collected = {
        str(item).strip()
        for item in (evidence.get("collected_evidence") or evidence.get("evidence_collected") or [])
        if str(item).strip()
    }
    logs = evidence.get("logs")
    if isinstance(logs, dict) and logs:
        if any(
            bool(content.get("current")) if isinstance(content, dict) else bool(str(content).strip())
            for content in logs.values()
        ):
            collected.add("current_logs")
        if any(
            isinstance(content, dict) and (
                "previous" in content or int(content.get("restart_count") or 0) > 0
            )
            for content in logs.values()
        ):
            collected.add("previous_logs")
    if isinstance(evidence.get("events"), list):
        collected.add("events")
    pod = evidence.get("pod") if isinstance(evidence.get("pod"), dict) else {}
    if pod:
        if "security_context" in pod or "securityContext" in pod:
            collected.add("pod_security_context")
        if pod.get("containers"):
            collected.add("last_state")
    workload = evidence.get("workload") if isinstance(evidence.get("workload"), dict) else {}
    if workload:
        collected.update({"workload_spec", "recent_changes"})
    storage = evidence.get("storage") if isinstance(evidence.get("storage"), list) else []
    if storage:
        collected.add("storage_chain")
        if any(isinstance(item, dict) and ("pvc_phase" in item or item.get("missing")) for item in storage):
            collected.add("pvc_binding")
        if any(isinstance(item, dict) and "storage_class" in item for item in storage):
            collected.add("storage_class")
    if isinstance(evidence.get("services"), list):
        collected.add("service_endpoints")
    if isinstance(evidence.get("node"), dict) and evidence.get("node"):
        collected.update({"node_conditions", "node_capacity", "node_pressure", "node_labels", "system_pods"})
    for evidence_id in (
        "cluster_inventory", "control_plane_health", "workload_inventory", "gpu_health",
        "node_system_metrics", "node_system_logs", "collector_status", "telemetry_pipeline",
        "data_freshness", "query_schema", "sample_records", "query_error",
        "query_validation", "entity_inventory", "topology_model", "ebpf_flows",
        "trace_relationships",
    ):
        if evidence_id in evidence and evidence.get(evidence_id) not in (None, "", [], {}):
            collected.add(evidence_id)
    topology = evidence.get("topology") if isinstance(evidence.get("topology"), dict) else {}
    if topology.get("nodes"):
        collected.add("entity_inventory")
    if topology.get("edges"):
        collected.update({"topology_model", "dependency_topology"})
        if any(
            isinstance(item, dict)
            and str(item.get("source_system") or "").startswith(("ebpf_", "hubble", "cilium"))
            for item in topology.get("edges") or []
        ):
            collected.add("ebpf_flows")
    diagnostics = evidence.get("diagnostics") if isinstance(evidence.get("diagnostics"), dict) else {}
    collected.update(str(key) for key, value in diagnostics.items() if value is not None)
    return collected


def _attempted_skill_ids(payload: dict[str, Any]) -> set[str]:
    plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else {}
    continuation = (
        plan.get("continuation_context")
        if isinstance(plan.get("continuation_context"), dict)
        else {}
    )
    attempted = {
        str(item).strip()
        for item in (
            *(plan.get("_attempted_skill_ids") or []),
            *(continuation.get("attempted_skill_ids") or []),
        )
        if str(item).strip()
    }
    for item in plan.get("_prior_attempts") or []:
        if not isinstance(item, dict):
            continue
        skill_id = str(item.get("skill_id") or item.get("selected_skill_id") or "").strip()
        if skill_id and item.get("outcome") not in {"recovered", "succeeded"}:
            attempted.add(skill_id)
    return attempted


SKILL_USAGE_FIELDS = (
    "matched",
    "selected",
    "planned",
    "approval_requested",
    "executed",
    "succeeded",
    "failed",
    "rolled_back",
)


class OpsSkillRegistry:
    """Thread-safe Skill registry that uses the standard Agent Skills directory as the source of truth. """

    def __init__(self, path: Path, legacy_path: Path | None = None):
        # 兼容早期 ``OpsSkillRegistry(skills.json)`` 调用; 新部署应直接传目录. 
        if path.suffix.lower() == ".json":
            self.root = path.with_name(f"{path.stem}.d")
            self.legacy_path = legacy_path or path
        else:
            self.root = path
            self.legacy_path = legacy_path
        self.path = self.root
        self.metrics_path = self.root / "_usage.json"
        self._lock = threading.RLock()
        self._skills: dict[str, dict[str, Any]] = {}
        self._usage: dict[str, dict[str, Any]] = {}
        self._writable = True
        self._load_errors: list[str] = []
        self._load()
        self._load_usage()

    def _load_usage(self) -> None:
        with self._lock:
            try:
                if self.metrics_path.is_file():
                    raw = json.loads(self.metrics_path.read_text(encoding="utf-8"))
                    items = raw.get("skills") if isinstance(raw, dict) else {}
                    if isinstance(items, dict):
                        self._usage = {
                            str(skill_id): self._normalize_usage(value)
                            for skill_id, value in items.items()
                            if isinstance(value, dict)
                        }
            except Exception as exc:
                self._load_errors.append(f"usage:{type(exc).__name__}:{exc}")

    @staticmethod
    def _normalize_usage(value: dict[str, Any] | None = None) -> dict[str, Any]:
        value = value or {}
        return {
            **{field: max(0, int(value.get(field) or 0)) for field in SKILL_USAGE_FIELDS},
            "incidents_handled": max(0, int(value.get("incidents_handled") or 0)),
            "incidents_resolved": max(0, int(value.get("incidents_resolved") or 0)),
            "incidents_unresolved": max(0, int(value.get("incidents_unresolved") or 0)),
            "event_receipts": [
                str(item) for item in (value.get("event_receipts") or []) if str(item)
            ][-1000:],
            "incident_receipts": {
                str(key): str(outcome)
                for key, outcome in (value.get("incident_receipts") or {}).items()
                if str(key) and str(outcome) in {"handled", "resolved", "unresolved"}
            },
            "last_matched_at": str(value.get("last_matched_at") or ""),
            "last_selected_at": str(value.get("last_selected_at") or ""),
            "last_planned_at": str(value.get("last_planned_at") or ""),
            "last_executed_at": str(value.get("last_executed_at") or ""),
            "last_succeeded_at": str(value.get("last_succeeded_at") or ""),
            "last_failed_at": str(value.get("last_failed_at") or ""),
            "last_resolved_at": str(value.get("last_resolved_at") or ""),
        }

    def _persist_usage(self) -> None:
        if not self._writable:
            return
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "updated_at": _now(),
                "skills": self._usage,
            }
            temporary = self.metrics_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
            os.replace(temporary, self.metrics_path)
        except Exception as exc:
            self._load_errors.append(f"usage-persist:{type(exc).__name__}:{exc}")

    def _load(self):
        with self._lock:
            builtin_by_id = {
                str(item["id"]): deepcopy(item)
                for item in DEFAULT_OPERATOR_SKILLS
            }

            def merge_builtin_policy(record: dict[str, Any]) -> tuple[dict[str, Any], bool]:
                """Apply the application-shipped policy on the first upgraded boot.

                Older releases loaded ``ops-skills.json`` before materialising
                Agent Skill packages.  That legacy record could therefore
                shadow a newer built-in for one complete process lifetime.  In
                production this left the old CrashLoop Skill executable and
                terminal even though the image contained a routing-only
                definition.  A built-in id is an application-owned security
                boundary, so persisted data may retain only its enable/disable
                state and creation metadata; policy and runtime ownership
                always come from the running application.
                """
                builtin = builtin_by_id.get(str(record.get("id") or ""))
                if not builtin:
                    return record, False
                merged = {
                    **deepcopy(builtin),
                    "enabled": bool(record.get("enabled", True)),
                    "lifecycle": record.get("lifecycle") or "published",
                    "created_at": record.get("created_at"),
                    "builtin": True,
                }
                current_policy = self._normalize(
                    deepcopy(record),
                    actor=record.get("updated_by") or "policy-migration-check",
                )
                shipped_policy = self._normalize(
                    deepcopy(merged),
                    actor="builtin-policy-migration",
                )
                policy_changed = any(
                    current_policy.get(key) != shipped_policy.get(key)
                    for key in (
                        "version", "name", "category", "summary",
                        "symptoms", "applies_to", "evidence_required",
                        "evidence_any_of", "diagnostic_steps", "allowed_actions",
                        "success_criteria", "risk", "rollback", "script_policy",
                        "execution_ready", "runtime_handler", "execution_model",
                        "continuation_capable", "skill_type", "selection_role",
                        "dimensions", "progressive_evidence", "routing_only",
                        "handoff_required", "workflow_phases",
                        "evidence_failure_policy", "completion_contract",
                        "builtin",
                    )
                )
                return merged, policy_changed

            current_packaged_builtins: dict[str, bool] = {}

            def packaged_builtin_is_current(skill_id: str) -> bool:
                """Avoid replaying a completed legacy migration on every boot."""
                if skill_id in current_packaged_builtins:
                    return current_packaged_builtins[skill_id]
                package_dir = self.root / skill_id
                try:
                    packaged = read_package(package_dir)
                    _, changed = merge_builtin_policy(packaged)
                    current_packaged_builtins[skill_id] = not changed
                except Exception:
                    current_packaged_builtins[skill_id] = False
                return current_packaged_builtins[skill_id]

            self._skills = {
                item["id"]: self._normalize(deepcopy(item), actor="builtin-loader")
                for item in DEFAULT_OPERATOR_SKILLS
            }
            upgraded_builtin_ids: set[str] = set()
            if self.legacy_path and self.legacy_path.exists():
                try:
                    raw = json.loads(self.legacy_path.read_text(encoding="utf-8"))
                    for item in raw.get("skills", []) if isinstance(raw, dict) else raw:
                        if isinstance(item, dict) and item.get("id"):
                            merged, upgraded = merge_builtin_policy(item)
                            # A current standard package proves that the legacy
                            # record was already migrated on an earlier boot.
                            # Continue applying the shipped in-memory policy,
                            # but do not emit another migration receipt or
                            # rewrite the package forever.
                            if upgraded and packaged_builtin_is_current(str(item["id"])):
                                upgraded = False
                            if upgraded:
                                upgraded_builtin_ids.add(str(item["id"]))
                                self._load_errors.append(
                                    f"builtin-policy-upgraded:{item['id']}:legacy"
                                )
                            self._skills[str(item["id"])] = self._normalize(
                                merged,
                                actor=item.get("updated_by") or "store",
                            )
                except Exception as exc:
                    self._load_errors.append(f"legacy:{type(exc).__name__}:{exc}")
            try:
                self.root.mkdir(parents=True, exist_ok=True)
                for skill_file in sorted(self.root.glob("*/SKILL.md")):
                    try:
                        record = read_package(skill_file.parent)
                        record, upgraded = merge_builtin_policy(record)
                        if upgraded:
                            upgraded_builtin_ids.add(str(record["id"]))
                            self._load_errors.append(
                                f"builtin-policy-upgraded:{record['id']}:package"
                            )
                        self._skills[record["id"]] = self._normalize(record, actor=record.get("updated_by") or "package-loader")
                    except Exception as exc:
                        self._load_errors.append(f"{skill_file.parent.name}:{type(exc).__name__}:{exc}")
                # 首次启动时把内置 Skill 和旧 JSON 原子迁移为标准目录包. 
                for skill in self._skills.values():
                    package_dir = self.root / str(skill["id"])
                    if not (package_dir / "SKILL.md").exists() or skill["id"] in upgraded_builtin_ids:
                        write_package(self.root, skill)
            except Exception as exc:
                self._writable = False
                self._load_errors.append(f"store:{type(exc).__name__}:{exc}")

    def _persist(self, skill_ids: list[str] | None = None):
        if not self._writable:
            return
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            selected = (
                [self._skills[skill_id] for skill_id in skill_ids if skill_id in self._skills]
                if skill_ids is not None
                else list(self._skills.values())
            )
            for skill in selected:
                package_dir = write_package(self.root, skill)
                skill["package_path"] = str(package_dir)
                skill["portable"] = True
                skill["format"] = AGENT_SKILL_SPEC
        except Exception as exc:
            self._writable = False
            self._load_errors.append(f"persist:{type(exc).__name__}:{exc}")

    @staticmethod
    def _next_version(value: str) -> str:
        match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(value or ""))
        if not match:
            return "1.0.0"
        major, minor, patch = (int(part) for part in match.groups())
        return f"{major}.{minor}.{patch + 1}"

    def _normalize(self, item: dict[str, Any], *, actor: str) -> dict[str, Any]:
        raw_id = str(item.get("id") or f"ops-{item.get('category') or 'custom'}-{uuid.uuid4().hex[:8]}").strip()
        skill_id = normalize_skill_name(raw_id)
        now = _now()
        raw_script_policy = item.get("script_policy") or {}
        script_policy = {
            "enabled": bool(raw_script_policy.get("enabled", False)),
            "script_id": str(raw_script_policy.get("script_id") or "").strip(),
            "trigger_conditions": [
                str(x).strip() for x in raw_script_policy.get("trigger_conditions") or [] if str(x).strip()
            ],
            "trigger_description": _clip(raw_script_policy.get("trigger_description") or "", 1200),
            "timeout_seconds": max(10, min(600, int(raw_script_policy.get("timeout_seconds") or 120))),
            "require_confirmation": True,
        }
        normalized = {
            "id": skill_id,
            "name": str(item.get("name") or skill_id).strip(),
            "description": _clip(item.get("description") or item.get("summary") or "", 1024),
            "category": str(item.get("category") or "custom").strip(),
            "summary": _clip(item.get("summary") or item.get("description") or ""),
            "instructions": _clip(item.get("instructions") or "", 20000),
            "version": str(item.get("version") or "1.0.0"),
            "symptoms": [str(x).strip() for x in (item.get("symptoms") or item.get("triggers") or []) if str(x).strip()],
            "applies_to": [str(x).strip() for x in (item.get("applies_to") or []) if str(x).strip()],
            "evidence_required": [str(x).strip() for x in (item.get("evidence_required") or []) if str(x).strip()],
            "evidence_any_of": [
                [str(x).strip() for x in group if str(x).strip()]
                for group in (item.get("evidence_any_of") or [])
                if isinstance(group, (list, tuple)) and any(str(x).strip() for x in group)
            ],
            "diagnostic_steps": [str(x).strip() for x in (item.get("diagnostic_steps") or item.get("steps") or []) if str(x).strip()],
            "allowed_actions": [str(x).strip() for x in (item.get("allowed_actions") or []) if str(x).strip()],
            "success_criteria": [str(x).strip() for x in (item.get("success_criteria") or []) if str(x).strip()],
            "risk": str(item.get("risk") or "medium").lower(),
            "rollback": _clip(item.get("rollback") or ""),
            "owner": str(item.get("owner") or actor or "operator").strip(),
            "enabled": bool(item.get("enabled", True)),
            "lifecycle": str(item.get("lifecycle") or ("published" if item.get("enabled", True) else "candidate")),
            "script_policy": script_policy,
            "builtin": bool(item.get("builtin", False)),
            "created_at": item.get("created_at") or now,
            "updated_at": now,
            "updated_by": actor,
            "format": str(item.get("format") or AGENT_SKILL_SPEC),
            "portable": bool(item.get("portable", True)),
            "execution_ready": bool(item.get("execution_ready", bool(item.get("allowed_actions")))),
            # Only application-shipped built-ins may own a privileged runtime
            # handler. Imported/custom packages remain portable policy Skills
            # and must map to the ordinary host action catalog.
            "runtime_handler": str(item.get("runtime_handler") or "").strip() if item.get("builtin") else "",
            "execution_model": (
                "executable_builtin_skill"
                if item.get("builtin") and item.get("runtime_handler")
                else "host_action_mapping"
            ),
            "continuation_capable": bool(
                item.get("continuation_capable")
                and item.get("builtin")
                and item.get("runtime_handler")
            ),
            "skill_type": str(
                item.get("skill_type")
                or ("recovery" if item.get("execution_ready", bool(item.get("allowed_actions"))) else "analysis")
            ).strip().lower(),
            "selection_role": str(item.get("selection_role") or "primary").strip().lower(),
            "dimensions": [
                str(value).strip()
                for value in (item.get("dimensions") or [])
                if str(value).strip()
            ][:12],
            "progressive_evidence": [
                {
                    "stage": str(stage.get("stage") or f"stage-{index + 1}").strip()[:80],
                    "evidence": [
                        str(value).strip()
                        for value in (stage.get("evidence") or [])
                        if str(value).strip()
                    ][:16],
                    "optional": bool(stage.get("optional", False)),
                    "any_of": bool(stage.get("any_of", False)),
                    "stop_when": _clip(stage.get("stop_when") or "", 800),
                }
                for index, stage in enumerate(item.get("progressive_evidence") or [])
                if isinstance(stage, dict)
            ][:8],
            "routing_only": bool(item.get("routing_only", False)),
            "handoff_required": bool(item.get("handoff_required", False)),
            "workflow_phases": [
                {
                    "id": str(phase.get("id") or f"phase-{index + 1}").strip()[:80],
                    "must": bool(phase.get("must", True)),
                    "description": _clip(phase.get("description") or "", 1200),
                }
                for index, phase in enumerate(item.get("workflow_phases") or [])
                if isinstance(phase, dict)
            ][:12],
            "evidence_failure_policy": _clip(item.get("evidence_failure_policy") or "", 2000),
            "completion_contract": _clip(item.get("completion_contract") or "", 2000),
            "package_path": str(item.get("package_path") or self.root / skill_id),
            "package_files": int(item.get("package_files") or 0),
            "bundled_scripts": [str(x) for x in item.get("bundled_scripts") or []],
            "bundled_scripts_trusted": False,
            "unsupported_actions": [str(x) for x in item.get("unsupported_actions") or []],
            "checksum": str(item.get("checksum") or ""),
        }
        if normalized["risk"] not in {"low", "medium", "high"}:
            normalized["risk"] = "medium"
        if normalized["lifecycle"] not in {"candidate", "published", "disabled"}:
            normalized["lifecycle"] = "published" if normalized["enabled"] else "candidate"
        if normalized["enabled"] and normalized["lifecycle"] == "candidate":
            normalized["lifecycle"] = "published"
        if normalized["skill_type"] not in {"recovery", "inspection", "analysis", "ingestion", "modeling", "router"}:
            normalized["skill_type"] = "recovery" if normalized["execution_ready"] else "analysis"
        if normalized["selection_role"] not in {"primary", "supporting"}:
            normalized["selection_role"] = "primary"
        return normalized

    def list(self) -> dict[str, Any]:
        with self._lock:
            skills = sorted(self._skills.values(), key=lambda item: (not item.get("enabled", True), item.get("category", ""), item.get("name", "")))
            public_skills = []
            for skill in skills:
                item = deepcopy(skill)
                item["usage"] = deepcopy(self._normalize_usage(self._usage.get(str(skill.get("id")))))
                public_skills.append(item)
            return {
                "status": "ok",
                "writable": self._writable,
                "store_path": str(self.root),
                "store_format": AGENT_SKILL_SPEC,
                "load_errors": deepcopy(self._load_errors[-20:]),
                "skills": public_skills,
                "summary": {
                    "total": len(skills),
                    "enabled": sum(1 for item in skills if item.get("enabled", True)),
                    "builtin": sum(1 for item in skills if item.get("builtin")),
                    "custom": sum(1 for item in skills if not item.get("builtin")),
                    "portable": sum(1 for item in skills if item.get("portable")),
                    "execution_ready": sum(1 for item in skills if item.get("execution_ready")),
                    "candidates": sum(1 for item in skills if item.get("lifecycle") == "candidate"),
                },
            }

    def record_usage(self, skill_id: str, event: str, *, idempotency_key: str = "") -> dict[str, Any]:
        """Persist one lifecycle counter.

        ``executed`` is deliberately separate from matching, selection and
        approval so the UI never calls a recommendation an invocation.
        """
        if event not in SKILL_USAGE_FIELDS:
            raise ValueError(f"unsupported skill usage event: {event}")
        with self._lock:
            usage = self._normalize_usage(self._usage.get(skill_id))
            receipt = f"{event}:{idempotency_key}" if idempotency_key else ""
            if receipt and receipt in usage["event_receipts"]:
                return {**deepcopy(usage), "recorded": False}
            usage[event] += 1
            if receipt:
                usage["event_receipts"].append(receipt)
                del usage["event_receipts"][:-1000]
            now = _now()
            if event == "matched":
                usage["last_matched_at"] = now
            elif event == "selected":
                usage["last_selected_at"] = now
            elif event == "planned":
                usage["last_planned_at"] = now
            elif event == "executed":
                usage["last_executed_at"] = now
            elif event == "succeeded":
                usage["last_succeeded_at"] = now
            elif event == "failed":
                usage["last_failed_at"] = now
            self._usage[skill_id] = usage
            self._persist_usage()
            return {**deepcopy(usage), "recorded": True}

    def record_incident(self, skill_id: str, incident_id: str, outcome: str) -> dict[str, Any]:
        """Record Skill effectiveness once per independent incident.

        Stage retries are action invocations, not additional incidents. A later
        ``resolved`` outcome upgrades the existing incident receipt rather than
        inflating the denominator.
        """
        if outcome not in {"handled", "resolved", "unresolved"}:
            raise ValueError(f"unsupported incident outcome: {outcome}")
        incident_id = str(incident_id or "").strip()
        if not incident_id:
            return {**self._normalize_usage(self._usage.get(skill_id)), "recorded": False}
        with self._lock:
            usage = self._normalize_usage(self._usage.get(skill_id))
            previous = usage["incident_receipts"].get(incident_id)
            if previous == outcome or previous == "resolved":
                return {**deepcopy(usage), "recorded": False}
            if previous is None:
                usage["incidents_handled"] += 1
            if previous == "unresolved":
                usage["incidents_unresolved"] = max(0, usage["incidents_unresolved"] - 1)
            if outcome == "resolved":
                usage["incidents_resolved"] += 1
                usage["last_resolved_at"] = _now()
            elif outcome == "unresolved":
                usage["incidents_unresolved"] += 1
            usage["incident_receipts"][incident_id] = outcome
            # Bound persisted cardinality while keeping the most recent order.
            while len(usage["incident_receipts"]) > 1000:
                usage["incident_receipts"].pop(next(iter(usage["incident_receipts"])))
            self._usage[skill_id] = usage
            self._persist_usage()
            return {**deepcopy(usage), "recorded": True}

    def usage_stats(self) -> dict[str, Any]:
        with self._lock:
            rows = []
            totals = self._normalize_usage()
            for skill_id, skill in self._skills.items():
                usage = self._normalize_usage(self._usage.get(skill_id))
                for field in SKILL_USAGE_FIELDS:
                    totals[field] += usage[field]
                for field in ("incidents_handled", "incidents_resolved", "incidents_unresolved"):
                    totals[field] += usage[field]
                rows.append({
                    "skill_id": skill_id,
                    "skill_name": skill.get("name") or skill_id,
                    "category": skill.get("category") or "custom",
                    **usage,
                    "success_rate": (
                        round(usage["incidents_resolved"] / usage["incidents_handled"], 4)
                        if usage["incidents_handled"] else None
                    ) if usage["incidents_handled"] else (
                        round(usage["succeeded"] / usage["executed"], 4)
                        if usage["executed"] else None
                    ),
                    "success_rate_basis": "incidents" if usage["incidents_handled"] else "actions_fallback",
                    "action_success_rate": (
                        round(usage["succeeded"] / usage["executed"], 4)
                        if usage["executed"] else None
                    ),
                })
            rows.sort(key=lambda item: (
                -int(item["incidents_resolved"]),
                -(float(item["success_rate"]) if item["success_rate"] is not None else -1.0),
                -int(item["executed"]),
                item["skill_id"],
            ))
            return {
                "status": "ok",
                "definition": (
                    "matched/selected are deduplicated by the same fault and evidence stage; planned means an executable Skill handler has generated a plan; "
                    "only executed counts as real Action invocations within Skill calls; incidents_resolved/incidents_handled "
                    "are what measures the number of solved issues and the fault recovery success rate. "
                ),
                "totals": totals,
                "skills": rows,
            }

    def upsert(self, item: dict[str, Any], *, actor: str) -> dict[str, Any]:
        with self._lock:
            existing = self._skills.get(str(item.get("id") or ""))
            if existing and not item.get("version"):
                item = {**item, "version": self._next_version(existing.get("version", "1.0.0"))}
            normalized = self._normalize(item, actor=actor)
            if not normalized["symptoms"] and not normalized["summary"]:
                raise ValueError("A Skill needs at least a summary or symptoms so the AI can determine applicable scenarios")
            if not normalized["diagnostic_steps"]:
                raise ValueError("A Skill needs at least one diagnostic_steps to avoid capturing mere slogans")
            if not normalized["allowed_actions"]:
                raise ValueError("A Skill must at least declare allowed_actions, which must map to the platform action catalog")
            script_policy = normalized["script_policy"]
            if script_policy["enabled"]:
                if not script_policy["script_id"]:
                    raise ValueError("An enterprise-approved script ID must be selected when script-based disposal is enabled")
                if not script_policy["trigger_conditions"]:
                    raise ValueError("At least one trigger condition must be selected when script-based disposal is enabled")
                if len(script_policy["trigger_description"].strip()) < 8:
                    raise ValueError("Please use at least 8 characters to describe the specific fault scenario in which the script may be triggered")
            self._skills[normalized["id"]] = normalized
            self._persist([normalized["id"]])
            return deepcopy(normalized)

    def import_packages(
        self,
        filename: str,
        data: bytes,
        *,
        actor: str,
        supported_actions: set[str],
    ) -> list[dict[str, Any]]:
        """Imports the standard package; unknown actions remain in the package but never enter this platform's execution catalog. """
        with self._lock:
            raw_records = import_archive(self.root, filename, data)
            imported: list[dict[str, Any]] = []
            for raw in raw_records:
                requested_actions = [str(item) for item in raw.get("allowed_actions") or []]
                unknown = sorted(set(requested_actions) - supported_actions)
                raw["unsupported_actions"] = unknown
                raw["allowed_actions"] = [item for item in requested_actions if item in supported_actions]
                raw["execution_ready"] = bool(raw["allowed_actions"]) and not unknown
                raw["builtin"] = False
                raw["updated_by"] = actor
                normalized = self._normalize(raw, actor=actor)
                self._skills[normalized["id"]] = normalized
                imported.append(deepcopy(normalized))
            return imported

    def export_package(self, skill_id: str) -> tuple[str, bytes]:
        with self._lock:
            if skill_id not in self._skills:
                raise AgentSkillPackageError("Skill does not exist")
            package_dir = self.root / normalize_skill_name(skill_id)
            if not (package_dir / "SKILL.md").exists():
                write_package(self.root, self._skills[skill_id])
            return export_package(self.root, skill_id)

    def delete(self, skill_id: str, *, actor: str) -> dict[str, Any]:
        with self._lock:
            skill = self._skills.get(skill_id)
            if not skill:
                return {"status": "not_found", "id": skill_id}
            if skill.get("builtin"):
                skill["enabled"] = False
                skill["updated_at"] = _now()
                skill["updated_by"] = actor
                status = "disabled"
                self._persist([skill_id])
            else:
                self._skills.pop(skill_id, None)
                delete_package(self.root, skill_id)
                status = "deleted"
            return {"status": status, "id": skill_id}

    def match(self, payload: dict[str, Any], *, top_k: int = 5) -> dict[str, Any]:
        """Rank Skills with evidence-aware contextual utility.

        The LLM supplies hypotheses, not authority.  This router combines those
        hypotheses with live evidence coverage, historical outcomes, current
        lineage failures and risk.  Missing evidence may raise diagnostic
        priority, but the caller still blocks mutation until the Skill's
        evidence contract is satisfied.
        """
        query_tokens = _tokenize(payload)
        query_text = json.dumps(payload, ensure_ascii=False, default=str).lower()
        hypotheses = _root_cause_candidates(payload)
        collected_evidence = _collected_evidence_ids(payload)
        primary_hint, secondary_hints = _skill_routing_hints(payload)
        attempted_skill_ids = _attempted_skill_ids(payload)
        matches: list[dict[str, Any]] = []
        with self._lock:
            total_incidents = sum(
                self._normalize_usage(value).get("incidents_handled", 0)
                for value in self._usage.values()
            )
            for skill in self._skills.values():
                if not skill.get("enabled", True):
                    continue
                skill_id = str(skill.get("id") or "")
                skill_tokens = _tokenize({
                    "name": skill.get("name"),
                    "summary": skill.get("summary"),
                    "symptoms": skill.get("symptoms"),
                    "applies_to": skill.get("applies_to"),
                    "evidence_required": skill.get("evidence_required"),
                    "category": skill.get("category"),
                    "skill_type": skill.get("skill_type"),
                    "selection_role": skill.get("selection_role"),
                    "dimensions": skill.get("dimensions"),
                    "script_policy": skill.get("script_policy"),
                    "instructions": skill.get("instructions"),
                })
                hits = sorted(query_tokens & skill_tokens)
                symptom_hits = sorted(_tokenize(skill.get("symptoms")) & query_tokens)
                evidence_hits = sorted(_tokenize(skill.get("evidence_required")) & query_tokens)
                exact_symptoms = [
                    str(item).lower()
                    for item in skill.get("symptoms") or []
                    if str(item).strip() and str(item).lower() in query_text
                ]
                symptom_score = min(
                    1.0,
                    len(exact_symptoms) * 0.48
                    + len(symptom_hits) * 0.22
                    + min(0.3, len(hits) * 0.05),
                )
                applies_hits = sorted(_tokenize(skill.get("applies_to")) & query_tokens)
                category_hit = bool(
                    skill.get("category")
                    and str(skill.get("category")).lower() in query_tokens
                )
                environment_score = min(
                    1.0,
                    len(applies_hits) * 0.32
                    + len(evidence_hits) * 0.18
                    + (0.22 if category_hit else 0.0),
                )
                semantic_score = min(1.0, symptom_score * 0.72 + environment_score * 0.28)

                hypothesis_alignment = 0.0
                matched_hypotheses: list[dict[str, Any]] = []
                symptom_tokens = _tokenize(skill.get("symptoms"))
                for hypothesis in hypotheses:
                    hypothesis_text = str(hypothesis.get("text") or "")
                    hypothesis_tokens = _tokenize(hypothesis_text)
                    overlap = len(skill_tokens & hypothesis_tokens) / max(
                        1,
                        min(12, len(hypothesis_tokens)),
                    )
                    exact_hypothesis_symptoms = [
                        str(item).lower()
                        for item in skill.get("symptoms") or []
                        if str(item).strip() and str(item).lower() in hypothesis_text.lower()
                    ]
                    symptom_overlap = len(symptom_tokens & hypothesis_tokens) / max(
                        1,
                        min(8, len(symptom_tokens)),
                    )
                    alignment = min(
                        1.0,
                        overlap * 1.4
                        + symptom_overlap * 0.8
                        + min(0.75, len(exact_hypothesis_symptoms) * 0.38),
                    ) * _confidence(hypothesis.get("confidence"), 0.5)
                    if alignment > 0:
                        matched_hypotheses.append({
                            "rank": int(hypothesis.get("rank") or 0),
                            "confidence": round(_confidence(hypothesis.get("confidence"), 0.5), 4),
                            "alignment": round(alignment, 4),
                        })
                    hypothesis_alignment = max(hypothesis_alignment, alignment)

                model_prior = 0.0
                if primary_hint and skill_id == primary_hint:
                    model_prior = 1.0
                elif skill_id in secondary_hints:
                    model_prior = 0.58
                hypothesis_score = min(
                    1.0,
                    hypothesis_alignment * 0.50 + model_prior * 0.50,
                )

                required = [
                    str(item).strip()
                    for item in (skill.get("evidence_required") or [])
                    if str(item).strip()
                ]
                any_of_groups = [
                    [str(item).strip() for item in group if str(item).strip()]
                    for group in (skill.get("evidence_any_of") or [])
                    if isinstance(group, (list, tuple))
                ]
                evidence_checks = [
                    item in collected_evidence
                    for item in required
                ] + [
                    any(item in collected_evidence for item in group)
                    for group in any_of_groups
                    if group
                ]
                evidence_readiness = (
                    sum(1 for item in evidence_checks if item) / len(evidence_checks)
                    if evidence_checks
                    else 1.0
                )
                missing_evidence = [
                    item for item in required if item not in collected_evidence
                ] + [
                    f"any_of:{'|'.join(group)}"
                    for group in any_of_groups
                    if group and not any(item in collected_evidence for item in group)
                ]
                candidate_ambiguity = min(1.0, max(0, len(hypotheses) - 1) / 3)
                information_gain = (
                    min(1.0, len(missing_evidence) / max(1, len(evidence_checks)))
                    * candidate_ambiguity
                )

                if (
                    not hits
                    and not exact_symptoms
                    and hypothesis_score <= 0
                    and model_prior <= 0
                ):
                    continue

                usage = self._normalize_usage(self._usage.get(skill_id))
                executions = usage["executed"]
                posterior_success = (
                    (usage["incidents_resolved"] + 1) / (usage["incidents_handled"] + 2)
                    if usage["incidents_handled"]
                    else (usage["succeeded"] + 1) / (executions + 2)
                    if executions
                    else 0.5
                )
                risk_score = {"low": 1.0, "medium": 0.72, "high": 0.45}.get(str(skill.get("risk")), 0.6)
                recent_reliability_score = 0.7
                if executions:
                    failure_rate = (
                        (usage["incidents_handled"] - usage["incidents_resolved"])
                        / max(1, usage["incidents_handled"])
                        if usage["incidents_handled"]
                        else usage["failed"] / max(1, executions)
                    )
                    recent_reliability_score = max(
                        0.1,
                        min(1.0, posterior_success * (1.0 - failure_rate * 0.35)),
                    )
                exploration = min(
                    1.0,
                    math.sqrt(
                        math.log(max(2, total_incidents + 2))
                        / max(1, usage["incidents_handled"] + 1)
                    ) / 1.4,
                )
                failure_penalty = 0.0
                if skill_id in attempted_skill_ids:
                    # A failed stage of a continuation-capable Skill is new
                    # evidence for its next stage, not proof that the whole
                    # Skill is wrong. Non-continuation Skills are penalized so
                    # the same failed remediation is not selected repeatedly.
                    failure_penalty = 0.0 if skill.get("continuation_capable") else 0.30

                if hypotheses:
                    weights = {
                        "semantic_similarity": 0.22,
                        "hypothesis_alignment": 0.28,
                        "evidence_readiness": 0.18,
                        "posterior_success": 0.10,
                        "least_privilege": 0.08,
                        "recency_reliability": 0.10,
                        "information_gain": 0.04,
                    }
                else:
                    weights = {
                        "semantic_similarity": 0.38,
                        "hypothesis_alignment": 0.00,
                        "evidence_readiness": 0.20,
                        "posterior_success": 0.14,
                        "least_privilege": 0.10,
                        "recency_reliability": 0.14,
                        "information_gain": 0.04,
                    }
                raw_score = (
                    semantic_score * weights["semantic_similarity"]
                    + hypothesis_score * weights["hypothesis_alignment"]
                    + evidence_readiness * weights["evidence_readiness"]
                    + posterior_success * weights["posterior_success"]
                    + risk_score * weights["least_privilege"]
                    + recent_reliability_score * weights["recency_reliability"]
                    + information_gain * weights["information_gain"]
                )
                concrete_incident = any(
                    term in query_text
                    for term in (
                        "crashloop", "permission denied", "not writable", "failedmount",
                        "imagepull", "oomkilled", "failedscheduling", "connection refused",
                        "unable to open", "can't open", "readonly", "back-off",
                    )
                )
                inspection_intent = any(
                    term in query_text
                    for term in (
                        "inspection", "inspection", "acceptance", "pre-upgrade", "health check", "recheck",
                    )
                )
                broad_diagnostic_penalty = (
                    0.18
                    if concrete_incident
                    and not inspection_intent
                    and str(skill.get("skill_type") or "") == "inspection"
                    else 0.0
                )
                supporting_role_penalty = (
                    0.12
                    if str(skill.get("selection_role") or "primary") == "supporting"
                    and model_prior < 0.5
                    else 0.0
                )
                raw_score = max(
                    0.0,
                    raw_score - broad_diagnostic_penalty - supporting_role_penalty,
                )
                # Exploration is reported for learning and tie-breaking only.
                # It cannot increase mutation confidence for an unproven Skill.
                diagnostic_priority = min(
                    0.99,
                    raw_score + exploration * information_gain * 0.06,
                )
                contextual_utility = max(0.0, raw_score - failure_penalty)
                inference_confidence = (
                    semantic_score * 0.35
                    + hypothesis_score * 0.35
                    + evidence_readiness * 0.30
                    if hypotheses
                    else semantic_score * 0.60 + evidence_readiness * 0.40
                )
                uncertainty = max(0.0, min(1.0, 1.0 - inference_confidence))
                score_breakdown = {
                    "symptom_log_match": round(symptom_score, 4),
                    "environment_match": round(environment_score, 4),
                    "semantic_similarity": round(semantic_score, 4),
                    "hypothesis_alignment": round(hypothesis_score, 4),
                    "model_skill_prior": round(model_prior, 4),
                    "evidence_readiness": round(evidence_readiness, 4),
                    "historical_success": round(posterior_success, 4),
                    "least_privilege": round(risk_score, 4),
                    "recency_reliability": round(recent_reliability_score, 4),
                    "information_gain": round(information_gain, 4),
                    "exploration": round(exploration, 4),
                    "lineage_failure_penalty": round(failure_penalty, 4),
                    "broad_diagnostic_penalty": round(broad_diagnostic_penalty, 4),
                    "supporting_role_penalty": round(supporting_role_penalty, 4),
                    "inference_confidence": round(inference_confidence, 4),
                }
                # Utility ranks alternatives; confidence answers a different
                # question: is the current live evidence strong enough to
                # authorize this Skill's approval flow?  Ranking blends both:
                # current-incident evidence remains dominant enough that a
                # generic low-risk diagnostic cannot outrank a more specific
                # root-cause Skill merely because its mutation risk is lower.
                # Risk still controls approval/execution and calibrates 65% of
                # contextual utility; it never grants mutation authority.
                confidence = min(0.99, round(inference_confidence, 4))
                selection_utility = max(
                    0.0,
                    min(
                        0.99,
                        contextual_utility * 0.65 + confidence * 0.35,
                    ),
                )
                score_breakdown["contextual_utility"] = round(contextual_utility, 4)
                score_breakdown["selection_utility"] = round(selection_utility, 4)
                matches.append({
                    "skill": deepcopy(skill),
                    "score": round(selection_utility, 4),
                    "confidence": confidence,
                    "score_breakdown": score_breakdown,
                    "matched_terms": hits[:12],
                    "matched_symptoms": symptom_hits[:8],
                    "exact_symptoms": exact_symptoms[:8],
                    "matched_evidence": evidence_hits[:8],
                    "matched_hypotheses": matched_hypotheses[:4],
                    "evidence_readiness": round(evidence_readiness, 4),
                    "missing_evidence": missing_evidence,
                    "uncertainty": round(uncertainty, 4),
                    "diagnostic_priority": round(diagnostic_priority, 4),
                    "selection_algorithm": "contextual_bayesian_utility_v4",
                    "weights": weights,
                    "why": (
                        "Combines model candidate Root Causes, live evidence coverage, semantic similarity, posterior success rates for similar faults, "
                        "current fault chain failure records, and change risk calculation; Skills with less history only gain higher evidence collection priority, "
                        "and do not gain change permissions because of it. "
                    ),
                })
        matches.sort(key=lambda item: (
            -item["score"],
            -item["diagnostic_priority"],
            item["uncertainty"],
            1 if str((item.get("skill") or {}).get("selection_role") or "primary") == "supporting" else 0,
            item["skill"]["id"],
        ))
        return {
            "status": "ok",
            "matches": matches[: max(1, min(20, top_k))],
            "query_terms": sorted(query_tokens)[:80],
            "policy": (
                "ContextualBayesianSkillRouter/v4 jointly models candidate Root Causes, live evidence coverage, "
                "semantic similarity, Beta posterior success rates, risk, and current fault chain failure penalties; "
                "at execution time only the highest-utility Skill is selected, and below 70% read-only evidence collection runs first before re-ranking. "
            ),
            "execution_threshold": 0.70,
            "selection_algorithm": {
                "id": "contextual_bayesian_utility_v4",
                "hypothesis_count": len(hypotheses),
                "collected_evidence": sorted(collected_evidence),
                "mutation_guard": "evidence_contract_and_human_approval",
                "exploration_scope": "read_only_diagnostics_only",
            },
        }

    def steps_from_matches(self, matches: list[dict[str, Any]], *, limit: int = 2) -> list[dict[str, Any]]:
        steps: list[dict[str, Any]] = []
        for match in matches[:limit]:
            skill = match.get("skill") or {}
            for index, text in enumerate(skill.get("diagnostic_steps") or []):
                steps.append({
                    "id": f"skill:{skill.get('id')}:{index}",
                    "title": f"Ops Skill: {skill.get('name')}",
                    "description": text,
                    "status": "pending",
                    "skill_id": skill.get("id"),
                })
        return steps

    def agent_context(self, payload: dict[str, Any], *, top_k: int = 3, max_chars: int = 12000) -> list[dict[str, Any]]:
        """Load one primary Skill body; keep alternatives as lightweight metadata."""
        result = self.match(payload, top_k=top_k)
        matches = result.get("matches") or []
        primary_id = str((((matches[0] if matches else {}).get("skill") or {}).get("id") or ""))
        diagnosis = payload.get("diagnosis") if isinstance(payload.get("diagnosis"), dict) else {}
        routing = diagnosis.get("skill_routing") if isinstance(diagnosis.get("skill_routing"), dict) else {}
        dependencies = [
            item for item in (routing.get("skill_dependencies") or [])
            if isinstance(item, dict)
        ]
        dependent_ids = {
            str(item.get("to_skill_id") or "").strip()
            for item in dependencies
            if str(item.get("from_skill_id") or "").strip()
            and str(item.get("to_skill_id") or "").strip()
            and str(item.get("reason") or "").strip()
            and any(str(value).strip() for value in (item.get("gate_evidence") or []))
        }
        full_instruction_ids = {primary_id, *dependent_ids}
        context: list[dict[str, Any]] = []
        remaining = max_chars
        for index, match in enumerate(matches):
            if float(match.get("confidence") or 0) < 0.28 or remaining <= 0:
                continue
            skill = match.get("skill") or {}
            skill_id = str(skill.get("id") or "")
            instructions = ""
            if skill_id in full_instruction_ids:
                instructions = str(skill.get("instructions") or "")
                if not instructions:
                    try:
                        instructions = read_package(self.root / skill_id)["instructions"]
                    except Exception:
                        instructions = ""
                instructions = instructions[:remaining]
                remaining -= len(instructions)
            context.append({
                "name": skill_id,
                "display_name": skill.get("name"),
                "description": skill.get("description") or skill.get("summary"),
                "version": skill.get("version"),
                "instructions": instructions,
                "instructions_loaded": bool(instructions),
                "context_role": (
                    "primary"
                    if index == 0 else
                    "dependent"
                    if skill_id in dependent_ids else
                    "candidate_metadata"
                ),
                "evidence_required": skill.get("evidence_required") or [],
                "allowed_actions": skill.get("allowed_actions") or [],
                "success_criteria": skill.get("success_criteria") or [],
                "skill_type": skill.get("skill_type") or "recovery",
                "dimensions": skill.get("dimensions") or [],
                "progressive_evidence": skill.get("progressive_evidence") or [],
                "confidence": match.get("confidence"),
                "execution_ready": skill.get("execution_ready"),
            })
        return context
