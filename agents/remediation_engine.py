"""Evidence-driven remediation planning and approval policy."""
from __future__ import annotations

import json
import math
import os
import re
from copy import deepcopy
from typing import Any


ACTION_CATALOG: dict[str, dict[str, Any]] = {
    "apply_manifest": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the pre-change resource snapshot or delete the newly created object",
        "description": "Create or update a Kubernetes resource from an operator-approved manifest.",
    },
    "patch_resource": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the recorded pre-change resource snapshot",
        "description": "Patch any Kubernetes API resource after showing the exact target and diff.",
    },
    "delete_resource": {
        "risk": "high", "auto_allowed": False, "rollback": "recreate from the recorded pre-delete snapshot when the resource type permits it",
        "description": "Delete one explicitly targeted Kubernetes resource after approval.",
    },
    "run_shell": {
        "risk": "high", "auto_allowed": False, "rollback": "use the command-specific rollback steps shown in the approved plan",
        "description": "Run a displayed shell command inside the OpsForge runtime after step approval.",
    },
    "exec_pod": {
        "risk": "high", "auto_allowed": False, "rollback": "use the command-specific rollback steps shown in the approved plan",
        "description": "Run a displayed command in one explicitly targeted Pod/container after step approval.",
    },
    "exec_node": {
        "risk": "high", "auto_allowed": False, "rollback": "use the command-specific rollback steps shown in the approved plan",
        "description": "Run a displayed command on one Kubernetes node through the controlled node executor after step approval.",
    },
    "create_workload": {
        "risk": "high", "auto_allowed": False, "rollback": "delete the newly created workload after approval",
        "description": "Create one validated apps/v1 Deployment, StatefulSet or DaemonSet from the release gate.",
    },
    "progressive_rollout": {
        "risk": "high", "auto_allowed": False,
        "rollback": "abort the Argo Rollout and restore the previous stable ReplicaSet",
        "description": "Create an Argo Rollout from a live Deployment and stop at the algorithm-approved canary ceiling.",
    },
    "promote_progressive_rollout": {
        "risk": "high", "auto_allowed": False,
        "rollback": "abort the Argo Rollout and restore the previous stable ReplicaSet",
        "description": "Fully promote a validated canary after a second human approval and a fresh SRE gate check.",
    },
    "abort_progressive_rollout": {
        "risk": "high", "auto_allowed": False,
        "rollback": "submit a new release from the desired immutable image after the incident is understood",
        "description": "Abort a progressive release and return traffic/capacity to the previous stable ReplicaSet.",
    },
    "patch_workload": {
        "risk": "medium", "auto_allowed": True, "rollback": "restore the previous workload template",
        "description": "Patch Deployment, StatefulSet or DaemonSet pod template/replicas.",
    },
    "restart": {
        "risk": "medium", "auto_allowed": True, "rollback": "not applicable; rollout is convergent",
        "description": "Trigger a controlled rolling restart.",
    },
    "scale_out": {
        "risk": "medium", "auto_allowed": True, "rollback": "restore the previous replica count",
        "description": "Increase workload replicas within the configured cap.",
    },
    "recreate_pod": {
        "risk": "medium", "auto_allowed": True, "rollback": "controller recreates the pod from the unchanged template",
        "description": "Delete one controller-owned unhealthy pod for clean rescheduling.",
    },
    "replace_immutable_workload": {
        "risk": "high", "auto_allowed": False,
        "rollback": "recreate the saved live Pod/Job object with its previous pod template",
        "description": "Replace one standalone Pod or immutable Job from a server-side live snapshot after showing the bounded template patch.",
    },
    "patch_hpa": {
        "risk": "medium", "auto_allowed": True, "rollback": "restore previous HPA min/max replicas",
        "description": "Adjust HPA bounds without changing its metric semantics.",
    },
    "expand_pvc": {
        "risk": "high", "auto_allowed": False, "rollback": "volume expansion is normally irreversible",
        "description": "Expand a bound PVC when its StorageClass supports expansion.",
    },
    "create_pvc": {
        "risk": "high", "auto_allowed": False, "rollback": "delete the new PVC only after confirming no business data was written",
        "description": "Create a missing PersistentVolumeClaim from workload evidence and approved storage policy.",
    },
    "create_pv": {
        "risk": "high", "auto_allowed": False, "rollback": "delete the PV only after confirming reclaim policy and data safety",
        "description": "Create a statically bound PersistentVolume when the storage backend template is configured.",
    },
    "patch_workload_volume": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the previous workload volume claim reference",
        "description": "Patch a workload volume reference after PVC/PV evidence proves the original claim is wrong.",
    },
    "patch_workload_runtime_security": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the previous pod template security/initContainer section",
        "description": "Patch pod security context or a bounded initContainer when storage ownership evidence proves fsGroup alone is insufficient.",
    },
    "cordon_node": {
        "risk": "high", "auto_allowed": False, "rollback": "uncordon the node",
        "description": "Stop new scheduling on a proven unhealthy node.",
    },
    "evict_pod": {
        "risk": "high", "auto_allowed": False, "rollback": "controller recreates the pod; PDB is honored",
        "description": "Evict a pod through the policy API for node maintenance.",
    },
    "uncordon_node": {
        "risk": "high", "auto_allowed": False, "rollback": "cordon the node again",
        "description": "Return a recovered node to scheduling after condition and capacity verification.",
    },
    "rollback_workload": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the superseded immutable image reference",
        "description": "Patch a workload back to a previously observed immutable image/template revision.",
    },
    "patch_service": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the previous selector and port map",
        "description": "Repair a proven Service selector or port mismatch using a bounded patch.",
    },
    "patch_service_account": {
        "risk": "medium", "auto_allowed": True, "rollback": "remove the injected imagePullSecret from the ServiceAccount",
        "description": "Attach an approved imagePullSecret to a workload ServiceAccount.",
    },
    "create_configmap": {
        "risk": "high", "auto_allowed": False, "rollback": "delete the created ConfigMap after confirming no workload depends on it",
        "description": "Recreate a missing ConfigMap only from an operator-approved template.",
    },
    "patch_pdb": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the previous disruption budget",
        "description": "Repair a PDB deadlock after replica and availability evidence is collected.",
    },
    "db_restart_instance": {
        "risk": "high", "auto_allowed": False, "rollback": "follow the database HA/startup runbook and restore from the pre-change snapshot if needed",
        "description": "Restart a database instance through an approved external executor after connection, role and backup evidence is collected.",
    },
    "db_kill_session": {
        "risk": "high", "auto_allowed": False, "rollback": "application reconnects; keep the killed session evidence for audit",
        "description": "Terminate proven harmful database sessions such as runaway SQL, blocker sessions or abandoned long transactions.",
    },
    "db_expand_storage": {
        "risk": "high", "auto_allowed": False, "rollback": "storage expansion is normally irreversible; validate backup and capacity policy first",
        "description": "Expand database storage through an approved DBA/storage executor.",
    },
    "db_failover": {
        "risk": "high", "auto_allowed": False, "rollback": "execute the approved HA rollback or rejoin procedure",
        "description": "Perform a controlled database failover only when replication, role and application impact evidence supports it.",
    },
    "db_apply_parameter": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the previous parameter snapshot",
        "description": "Apply a bounded database parameter change through an approved executor.",
    },
    "vm_restart_service": {
        "risk": "medium", "auto_allowed": False, "rollback": "restore the previous service unit/configuration and restart again if needed",
        "description": "Restart a specific unhealthy OS service through an approved host executor.",
    },
    "vm_reboot": {
        "risk": "high", "auto_allowed": False, "rollback": "no in-place rollback; recover from snapshot or HA capacity if reboot fails",
        "description": "Reboot a virtual machine only after redundancy, service impact and console access are verified.",
    },
    "vm_expand_disk": {
        "risk": "high", "auto_allowed": False, "rollback": "disk expansion is normally irreversible; confirm snapshot and filesystem procedure",
        "description": "Expand a VM disk and filesystem through an approved virtualization/OS executor.",
    },
    "vm_run_approved_script": {
        "risk": "high", "auto_allowed": False, "rollback": "use the script-specific rollback instruction recorded in the approved script catalog",
        "description": "Run an enterprise-approved host script; arbitrary shell from the LLM is never accepted.",
    },
    "vm_snapshot": {
        "risk": "medium", "auto_allowed": False, "rollback": "delete the snapshot after the maintenance window or restore from it when approved",
        "description": "Create a VM snapshot before a risky remediation step.",
    },
    "middleware_rebalance": {
        "risk": "high", "auto_allowed": False, "rollback": "follow the middleware-specific rebalance rollback plan",
        "description": "Rebalance middleware traffic or partitions through an approved executor.",
    },
    "storage_expand_volume": {
        "risk": "high", "auto_allowed": False, "rollback": "storage expansion is normally irreversible; confirm pool capacity and snapshot policy",
        "description": "Expand enterprise storage volume through an approved storage executor.",
    },
    "network_apply_policy": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the pre-change ACL or security-policy snapshot",
        "description": "Apply one bounded network policy change through an approved network executor.",
    },
    "network_switch_route": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the previous route, priority and next-hop snapshot",
        "description": "Switch one approved route after path, redundancy and blast-radius evidence is complete.",
    },
    "network_update_load_balancer": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the previous listener, pool-member or DNS snapshot",
        "description": "Update a bounded load-balancer or DNS setting through an approved executor.",
    },
    "network_restore_interface": {
        "risk": "high", "auto_allowed": False, "rollback": "restore the previous interface, VLAN and aggregation snapshot",
        "description": "Restore a proven faulty interface or link configuration through an approved executor.",
    },
    "infra_run_approved_action": {
        "risk": "high", "auto_allowed": False, "rollback": "use the external executor returned rollback plan",
        "description": "Generic non-Kubernetes infrastructure action routed to an approved external executor.",
    },
}

ACTION_OPERATOR_GUIDANCE: dict[str, dict[str, str]] = {
    "apply_manifest": {"label": "Apply Kubernetes YAML", "when_to_use": "AI/Skill has generated the complete declarative change from the real object.", "operator_note": "Show the complete YAML and resource diff before execution; human confirmation is required."},
    "patch_resource": {"label": "Modify Kubernetes resources", "when_to_use": "Needs to modify Workload, ConfigMap, Secret, PV/PVC or other API resources.", "operator_note": "Before execution, lock apiVersion/kind/namespace/name and save the original object."},
    "delete_resource": {"label": "Delete Kubernetes resources", "when_to_use": "Evidence proves the target object must be deleted and the impact scope is controllable.", "operator_note": "High risk: the deletion target and a recoverable snapshot must be shown."},
    "run_shell": {"label": "Run Platform Shell", "when_to_use": "Skill needs to run diagnostic or handling commands in the OpsForge execution environment.", "operator_note": "The full command, timeout, risk, and rollback method must be confirmed step by step."},
    "exec_pod": {"label": "Run Pod Commands", "when_to_use": "Need to enter a specific Pod/container to collect evidence or perform handling.", "operator_note": "The full command and target must be confirmed step by step and audited via stdout/stderr. "},
    "exec_node": {"label": "Run Node Commands", "when_to_use": "Diagnostics or handling must be completed on the specified Kubernetes node host.", "operator_note": "Runs through the controlled node executor; a high-risk action confirmed step by step."},
    "create_workload": {"label": "Create a New Workload", "when_to_use": "Release governance has validated the complete YAML, and a new Deployment, StatefulSet or DaemonSet. ", "operator_note": "High risk; namespace, image, resources, probes,ServiceAccount and rollback method must be checked before creation."},
    "progressive_rollout": {"label": "Start SRE Canary Release", "when_to_use": "The existing Deployment 's immutable image or template change has passed the error budget and blast radius gates.", "operator_note": "High risk;Argo Rollouts only advances to the algorithm-approved canary ceiling and runs AnalysisRun, on every batch; full promotion afterwards requires human approval again."},
    "promote_progressive_rollout": {"label": "Approve Full Canary Promotion", "when_to_use": "All canary batches, live SLI and error budget reviews have all passed.", "operator_note": "High risk; remaining pause points are skipped and the new version is promoted to stableRS, and the live gate results are shown again before execution."},
    "abort_progressive_rollout": {"label": "Abort Canary and Roll Back", "when_to_use": "AnalysisRun, Pod health or business SLI checks fail, the blast radius must be limited immediately.", "operator_note": "High risk; restore the previous stableRS, and verify Ready/Available replica convergence."},
    "patch_workload": {"label": "Modify Workload configuration", "when_to_use": "Evidence confirms the Deployment/StatefulSet/DaemonSet 's image, probe, resource, replica, environment variable, or security context configuration is wrong.", "operator_note": "Only controlled fields are modified and the diff is shown before execution; roll back by restoring the original template."},
    "restart": {"label": "Rolling Restart of Components", "when_to_use": "Configuration is correct but the process is hung, connections are not refreshed, or the Workload needs to relaunch its Pod. ", "operator_note": "This does not fix misconfiguration; first confirm that there are enough replicas and the PDB allows the rolling update."},
    "scale_out": {"label": "Increase Replicas", "when_to_use": "CPU, concurrency, or traffic evidence shows insufficient capacity, and the application supports horizontal scaling.", "operator_note": "Scale only within the replica cap, and watch downstream dependencies and resource quotas."},
    "recreate_pod": {"label": "Recreate Unhealthy Pod", "when_to_use": "A single controller -managed Pod state is corrupted while the Workload template and other replicas are healthy.", "operator_note": "After deletion the controller recreates the pod from the original template; not suitable for template-level, storage-level, or all-replica failures."},
    "replace_immutable_workload": {"label": "Replace Immutable Pod/Job", "when_to_use": "The standalone Pod or Job 's PodSpec must be repaired, and Kubernetes does not allow in-place patch. ", "operator_note": "High risk; the live object is saved server-side first, then deleted and rebuilt from the approved patch; cannot be used for controller -managed Pod. "},
    "patch_hpa": {"label": "Adjust HPA bounds", "when_to_use": "HPA min/max bounds are blocking reasonable scale-up/scale-down, and metric semantics and data sources are normal.", "operator_note": "It does not change the metric algorithm; it only adjusts min/max replicas. "},
    "expand_pvc": {"label": "Expand PVC", "when_to_use": "Volume usage is near its cap,StorageClass explicitly supports expansion.", "operator_note": "Normally irreversible; verify filesystem expansion support and business backups."},
    "create_pvc": {"label": "Create Missing PVC", "when_to_use": "Workload explicitly references a nonexistent PVC, and storage policy, capacity, and access modes have been confirmed.", "operator_note": "High risk; creation is only allowed with an approved StorageClass or template."},
    "create_pv": {"label": "Create Static PV", "when_to_use": "Dynamic provisioning is unavailable, and the storage administrator has provided an approved backend path and binding information.", "operator_note": "High risk; it is strictly forbidden for the LLM to fabricate NFS, LUN or directory paths."},
    "patch_workload_volume": {"label": "Fix Volume Reference", "when_to_use": "Evidence proves the Workload references the wrong PVC, volume or mount configuration.", "operator_note": "High risk; complete storage-chain evidence and an original-configuration rollback point are required."},
    "patch_workload_runtime_security": {"label": "Fix Runtime Permissions", "when_to_use": "logs/events prove that mount directory ownership prevents the container from writing, and fsGroup approach is insufficient, requiring a controlled initContainer or a security context adjustment.", "operator_note": "High risk; must be confirmed step by step, allowing only bounded chown/chmod/mkdir permission-fix commands."},
    "cordon_node": {"label": "Cordon Node", "when_to_use": "The node clearly has pressure,NotReady, hardware, or runtime faults, and new Pod scheduling must be stopped.", "operator_note": "Only new scheduling is stopped; the existing Pod; is not migrated automatically; this is usually followed by controlled eviction."},
    "evict_pod": {"label": "Controlled eviction of Pod", "when_to_use": "needs to be migrated after node maintenance or cordoning, Pod, and the PDB allows the disruption.", "operator_note": "Carried out through the Eviction API honoring the PDB; high risk and requires human confirmation."},
    "uncordon_node": {"label": "Restore Node Scheduling", "when_to_use": "node Ready, pressure conditions have recovered, and capacity and system components have been verified.", "operator_note": "Before restoring, confirm the fault is cleared to avoid workloads landing on the problem node again."},
    "rollback_workload": {"label": "rollback Workload", "when_to_use": "The most recent release matches the incident timeline, and a verified stable image or template revision. ", "operator_note": "High risk; only roll back to a stable version that was actually observed."},
    "patch_service": {"label": "Fix Service", "when_to_use": "selector, port, or targetPort and Ready Pod clearly mismatch.", "operator_note": "High risk; wrong changes create a traffic black hole, so save the original selector and port mapping first."},
    "patch_service_account": {"label": "Fix ServiceAccount", "when_to_use": "Image pull failed and evidence confirms a missing enterprise-approved imagePullSecret binding.", "operator_note": "Only adding references to approved Secret is allowed; never read or modify the Secret plaintext."},
    "create_configmap": {"label": "Restore ConfigMap", "when_to_use": "Workload referenced ConfigMap is missing, and the platform already has an operator-approved configuration template.", "operator_note": "High risk; do not let the LLM generate production configuration values on its own."},
    "patch_pdb": {"label": "Fix PDB", "when_to_use": "PDB and the replica configuration form a release or eviction deadlock, and availability evidence is sufficient.", "operator_note": "High risk; during the change, continuously observe the available replicas and business SLO. "},
    "db_restart_instance": {"label": "Restart Database Instance", "when_to_use": "Connection, role, backup, and business impact evidence is complete, and the fault clearly requires instance-level recovery.", "operator_note": "High risk; must go through the DBA executor; the LLM is not allowed to directly execute SQL or system commands."},
    "db_kill_session": {"label": "Terminate Database Sessions", "when_to_use": "Evidence confirms a session is the direct root cause of lock waits, long transactions, or resource exhaustion.", "operator_note": "High risk; the session source,SQL summary, blocking chain, and business impact must be shown."},
    "db_expand_storage": {"label": "Expand Database Storage", "when_to_use": "Tablespace or disk capacity is near its limit, and backup and storage policies have been confirmed.", "operator_note": "Normally irreversible; requires DBA/storage administrator confirmation."},
    "db_failover": {"label": "Database Primary/Standby Failover", "when_to_use": "The primary is unavailable, or lag/errors have reached HA the HA runbook threshold, and the replica state satisfies takeover conditions.", "operator_note": "Extremely high risk; second confirmation and a business window/failback plan are required."},
    "db_apply_parameter": {"label": "Adjust Database Parameters", "when_to_use": "Parameter configuration has been proven to be the root cause of lock, connection, memory, or replication problems.", "operator_note": "The original parameter snapshot must be saved and the change scope limited."},
    "vm_restart_service": {"label": "Restart Host Service", "when_to_use": "A single OS service is faulty, and system resource and configuration evidence supports service-level recovery.", "operator_note": "Restart the specified service through a controlled executor; arbitrary shell. "},
    "vm_reboot": {"label": "Restart Virtual Machine", "when_to_use": "The host is unreachable, or a kernel/driver/or system-level fault exists, and there is business redundancy or a maintenance window.", "operator_note": "High risk; the snapshot, console,HA and impact scope must be confirmed."},
    "vm_expand_disk": {"label": "Expand Virtual Machine Disk", "when_to_use": "Filesystem capacity risk is clear, and snapshot, disk, and partition expansion steps have been confirmed.", "operator_note": "Normally irreversible; confirm the filesystem expansion command is run by an approved executor."},
    "vm_run_approved_script": {"label": "Run Approved Host Script", "when_to_use": "The enterprise script catalog already contains the matching script, and evidence and trigger conditions are fully satisfied.", "operator_note": "Skill only references the script ID, and does not store the script body."},
    "vm_snapshot": {"label": "Create Virtual Machine Snapshot", "when_to_use": "A rollback point is needed before a high-risk host change.", "operator_note": "Snapshots are not long-term backups; set a cleanup window."},
    "middleware_rebalance": {"label": "Middleware Rebalance", "when_to_use": "Kafka/queue/cache shards have skew, backlog, or node anomalies.", "operator_note": "Client impact and the rollback strategy must be confirmed."},
    "storage_expand_volume": {"label": "Expand Enterprise Storage Volume", "when_to_use": "Storage pool capacity, volume capacity, and business utilization evidence support expansion.", "operator_note": "Requires the storage platform executor and capacity approval."},
    "network_apply_policy": {"label": "Adjust Network Policy", "when_to_use": "Path and hit-count evidence proves the ACL/security policy is the direct root cause.", "operator_note": "High risk; only structured policy diffs are submitted, and affected subnets, business services, and rollback snapshots must be shown."},
    "network_switch_route": {"label": "Switch Network Route", "when_to_use": "The current path is faulty, and the backup path, next hop, and convergence conditions have all been verified.", "operator_note": "High risk; bidirectional paths, asymmetric routing, and the blast radius must be evaluated."},
    "network_update_load_balancer": {"label": "Adjust Load Balancer / DNS", "when_to_use": "Health check, member pool, or resolution evidence proves the ingress configuration is faulty.", "operator_note": "High risk; the listener, member, weight,TTL and original configuration snapshots must be retained."},
    "network_restore_interface": {"label": "Restore Interface / Link", "when_to_use": "Interface state, error counters,VLAN or link aggregation evidence confirms a configuration fault.", "operator_note": "High risk; redundant links and the device out-of-band management channel must be confirmed."},
    "infra_run_approved_action": {"label": "Run Infrastructure Approved Action", "when_to_use": "The resource type is connected to an external executor but has not yet been broken out into a dedicated action.", "operator_note": "The executor must return an audit ID, result, and rollback hints."},
}


EXPERT_PROBES = {
    "current_logs", "previous_logs", "events", "workload_spec", "pod_metrics", "node_pressure",
    "node_conditions", "node_capacity", "system_pods", "service_endpoints", "dns", "network_policy",
    "mesh_routes", "dependency_topology", "storage_chain", "node_storage", "csi_status",
    "pod_security_context", "image_pull_secrets", "registry_connectivity", "scheduler_constraints",
    "node_labels", "quota", "pvc_binding", "hpa", "traffic_baseline", "dependency_latency",
    "cni_events", "recent_changes", "pdb_state", "certificate_chain", "webhook_status",
    "config_ref_exists",
}


def _infer_expert_probe(text: str) -> str:
    """Map AI natural-language steps to the platform's real executable read-only probes."""
    lowered = str(text or "").lower()
    mappings = [
        (("previous", "previous run", "exit logs", "laststate"), "previous_logs"),
        (("log", "logs", "error stack", "error", "warning", "warn"), "current_logs"),
        (("event", "events", "failedscheduling", "failedmount"), "events"),
        (("pvc", "pv", "storageclass", "csi", "storage", "mount"), "storage_chain"),
        (("service", "endpoint", "selector", "traffic ingress"), "service_endpoints"),
        (("networkpolicy", "network policy"), "network_policy"),
        (("dns", "DNS resolution"), "dns"),
        (("node", "node", "diskpressure", "memorypressure"), "node_conditions"),
        (("pdb", "disruption"), "pdb_state"),
        (("quota", "limitrange", "quota"), "quota"),
        (("rollout", "revision", "recent changes", "image version", "rollback"), "recent_changes"),
        (("hpa", "scaling"), "hpa"),
        (("cmdb", "dependency", "call chain", "kafka"), "dependency_topology"),
        (("registry", "imagepull", "image registry", "pull"), "registry_connectivity"),
        (("workload", "deployment", "statefulset", "daemonset", "template", "configuration"), "workload_spec"),
    ]
    for terms, probe in mappings:
        if any(term in lowered for term in terms):
            return probe
    return "workload_spec"


def expert_steps_from_diagnosis(diagnosis: dict) -> list[dict[str, Any]]:
    """Convert this LLM diagnosis into differentiated steps that are executable, auditable, and bound to real probes."""
    steps: list[dict[str, Any]] = []
    for index, raw in enumerate((diagnosis.get("immediate_actions") or [])[:10], start=1):
        if isinstance(raw, dict):
            title = str(raw.get("title") or raw.get("step") or raw.get("action") or f"Expert step {index}").strip()
            description = str(raw.get("description") or raw.get("detail") or raw.get("purpose") or title).strip()
            requested_probe = str(raw.get("probe") or "").strip()
            probe = requested_probe if requested_probe in EXPERT_PROBES else _infer_expert_probe(f"{title} {description}")
            decision_rule = str(raw.get("decision_rule") or raw.get("decision") or "Decide the next branch based on the real evidence returned by this step.").strip()
            on_match = str(raw.get("on_match") or raw.get("action_if_matched") or raw.get("next_if_true") or "Proceed to the evidence-supported minimal change candidate.").strip()
            on_miss = str(raw.get("on_miss") or raw.get("action_if_not_matched") or raw.get("next_if_false") or "Rule out this branch and check the next candidate root cause.").strip()
            expected = raw.get("expected_evidence") or raw.get("evidence") or []
        else:
            text = str(raw or "").strip()
            if not text:
                continue
            title, _, detail = text.partition(": ")
            if not detail:
                title, _, detail = text.partition(":")
            title = title.strip() or f"Expert step {index}"
            description = detail.strip() or text
            probe = _infer_expert_probe(text)
            decision_rule = "Decide the next branch based on the real evidence returned by this step."
            on_match = "Proceed to the evidence-supported minimal change candidate."
            on_miss = "Rule out this branch and check the next candidate root cause."
            expected = []
        if not title:
            continue
        optional = probe in {"dependency_topology", "dependency_latency", "traffic_baseline", "mesh_routes"}
        steps.append({
            "id": probe, "sequence": index, "title": title[:120], "description": description[:500],
            "probe": probe, "expected_evidence": expected if isinstance(expected, list) else [str(expected)],
            "decision_rule": decision_rule[:500], "on_match": on_match[:500], "on_miss": on_miss[:500],
            "source": "llm_evidence_expert", "status": "pending", "optional": optional,
        })
    probe_priority = {
        "current_logs": 0,
        "previous_logs": 1,
        "pod_security_context": 2,
        "workload_spec": 3,
        "pvc_binding": 4,
        "storage_chain": 5,
        "events": 6,
        "recent_changes": 7,
        "service_endpoints": 20,
        "dependency_latency": 90,
        "traffic_baseline": 91,
        "mesh_routes": 92,
        "dependency_topology": 99,
    }
    steps.sort(key=lambda item: (probe_priority.get(str(item.get("probe") or ""), 50), int(item.get("sequence") or 0)))
    for sequence, item in enumerate(steps, start=1):
        item["sequence"] = sequence
    return steps


RUNBOOKS: dict[str, dict[str, Any]] = {
    "oom": {
        "title": "OOM / memory pressure recovery",
        "terms": ("oomkilled", "out of memory", "exit code 137", "out of memory", "insufficient memory"),
        "diagnostics": ("previous_logs", "workload_spec", "pod_metrics", "node_pressure"),
        "success": ("pod_ready", "restart_count_stable", "oom_absent"),
    },
    "probe": {
        "title": "Probe and slow-start recovery",
        "terms": ("liveness", "readiness", "startup probe", "probe failed", "connection refused", "context deadline exceeded", "Probe"),
        "diagnostics": ("current_logs", "previous_logs", "workload_spec", "service_endpoints"),
        "success": ("pod_ready", "endpoint_ready", "probe_failures_absent"),
    },
    "storage_permission": {
        "title": "Volume permission recovery",
        "terms": (
            "permission denied", "operation not permitted", "read-only file system",
            "can't create directory", "cannot create directory", "mkdir:",
            " is not writable", "paths_data", "path_data",
            "unable to open database file", "can't open database file", "cannot open database file",
            "could not open database file", "attempt to write a readonly database",
            "attempt to write a read-only database", "database is read-only",
            "failed to create lock file", "unable to create lock file",
            "failed to open pid file", "failed to create wal",
            "failed to create temporary file", "data directory is not writable",
            "permission denied", "directory permissions", "cannot create directory",
        ),
        "diagnostics": ("previous_logs", "storage_chain", "workload_spec", "pod_security_context"),
        "success": ("mount_events_absent", "pod_ready", "write_errors_absent"),
    },
    "storage_mount": {
        "title": "PVC / mount recovery",
        "terms": (
            "failedmount", "failedattachvolume", "mountvolume", "persistentvolumeclaim", "pvc", "mount failure",
            "unbound immediate persistentvolumeclaims", "no persistent volumes available", "volume binding",
        ),
        "diagnostics": ("storage_chain", "events", "node_storage", "csi_status"),
        "success": ("pvc_bound", "mount_events_absent", "pod_ready"),
    },
    "image_auth": {
        "title": "Image registry authentication recovery",
        "terms": ("imagepullbackoff", "errimagepull", "unauthorized", "authentication required", "pull access denied", "image pull"),
        "diagnostics": ("events", "workload_spec", "image_pull_secrets", "registry_connectivity"),
        "success": ("image_pulled", "pod_ready"),
    },
    "image_architecture": {
        "title": "Image architecture or runtime mismatch recovery",
        "terms": (
            "exec format error", "standard_init_linux.go", "cannot execute binary file",
            "no matching manifest for linux/amd64", "no matching manifest for linux/arm64",
            "image architecture", "platform mismatch", "image architecture", "architecture mismatch", "amd64", "arm64",
        ),
        "diagnostics": ("events", "previous_logs", "workload_spec", "node_labels", "recent_changes", "registry_connectivity"),
        "success": ("image_platform_matches_node", "pod_ready", "restart_count_stable"),
    },
    "config_missing": {
        "title": "Missing ConfigMap / configuration reference recovery",
        "terms": ("configmap", "not found", "couldn't find key", "optional: false", "configmap not found", "configuration not found", "missing configuration"),
        "diagnostics": ("events", "workload_spec", "recent_changes"),
        "success": ("config_ref_exists", "pod_ready", "restart_count_stable"),
    },
    "scheduling_capacity": {
        "title": "Scheduling and capacity recovery",
        "terms": ("failedscheduling", "insufficient cpu", "insufficient memory", "unschedulable", "unschedulable", "insufficient resources"),
        "diagnostics": ("events", "scheduler_constraints", "node_capacity", "quota", "pvc_binding"),
        "success": ("pod_scheduled", "pod_ready"),
    },
    "scheduling_constraints": {
        "title": "Affinity, taint and topology recovery",
        "terms": ("taint", "toleration", "node affinity", "pod affinity", "topology spread", "affinity", "taint"),
        "diagnostics": ("scheduler_constraints", "node_labels", "events", "workload_spec"),
        "success": ("pod_scheduled", "constraint_satisfied"),
    },
    "network_service": {
        "title": "Service discovery and endpoint recovery",
        "terms": ("no endpoints", "connection refused", "no route to host", "service unavailable", "endpoint", "service discovery"),
        "diagnostics": ("service_endpoints", "dns", "network_policy", "mesh_routes", "dependency_topology"),
        "success": ("endpoint_ready", "dependency_reachable", "error_rate_recovered"),
    },
    "dns_cni": {
        "title": "DNS / CNI recovery",
        "terms": ("dns", "coredns", "cni", "networkplugin", "failedcreatepodsandbox", "i/o timeout", "resolution failure"),
        "diagnostics": ("dns", "cni_events", "node_conditions", "network_policy"),
        "success": ("dns_resolves", "pod_sandbox_ready", "pod_ready"),
    },
    "cpu_saturation": {
        "title": "CPU saturation recovery",
        "terms": ("highcpu", "high cpu", "cpu usage", "cpu thrott", "high cpu", "highcpu"),
        "diagnostics": ("pod_metrics", "hpa", "workload_spec", "traffic_baseline", "dependency_latency"),
        "success": ("cpu_below_threshold", "latency_recovered", "error_rate_recovered"),
    },
    "node_pressure": {
        "title": "Node pressure containment",
        "terms": ("diskpressure", "memorypressure", "pidpressure", "notready", "node pressure", "node pressure"),
        "diagnostics": ("node_conditions", "node_capacity", "system_pods", "events"),
        "success": ("node_condition_recovered", "workloads_rescheduled"),
    },
    "crash_unknown": {
        "title": "CrashLoop evidence deep dive",
        "terms": ("crashloopbackoff", "back-off restarting", "crashloop", "repeated restarts", "container crash"),
        "diagnostics": ("current_logs", "previous_logs", "events", "workload_spec", "recent_changes", "dependency_topology"),
        "success": ("pod_ready", "restart_count_stable", "events_no_new_backoff"),
    },
    "rollout_regression": {
        "title": "Recent rollout regression recovery",
        "terms": ("progressdeadlineexceeded", "rollout", "revision", "new replicaset", "after a release", "after a change"),
        "diagnostics": ("recent_changes", "workload_spec", "previous_logs", "events", "dependency_topology"),
        "success": ("rollout_complete", "pod_ready", "restart_count_stable", "events_no_new_backoff"),
    },
    "service_selector": {
        "title": "Service selector / EndpointSlice repair",
        "terms": ("no endpoints", "endpointslice", "selector mismatch", "503 service unavailable", "service has no endpoints"),
        "diagnostics": ("service_endpoints", "workload_spec", "network_policy", "dependency_topology"),
        "success": ("endpoint_ready", "dependency_reachable", "error_rate_recovered"),
    },
    "pdb_deadlock": {
        "title": "PDB and rollout deadlock recovery",
        "terms": ("disruptionbudget", "pdb", "cannot evict pod", "too many unavailable", "eviction failed"),
        "diagnostics": ("pdb_state", "workload_spec", "events", "node_conditions"),
        "success": ("eviction_allowed", "rollout_complete", "replica_budget_safe"),
    },
    "quota_limit": {
        "title": "Quota / LimitRange admission recovery",
        "terms": ("exceeded quota", "resourcequota", "limitrange", "forbidden: exceeded", "insufficient quota"),
        "diagnostics": ("quota", "workload_spec", "node_capacity", "events"),
        "success": ("admission_allowed", "pod_scheduled", "pod_ready"),
    },
    "certificate_expiry": {
        "title": "Certificate and webhook trust recovery",
        "terms": ("x509", "certificate has expired", "tls handshake", "webhook", "certificate expired"),
        "diagnostics": ("current_logs", "events", "certificate_chain", "webhook_status", "dependency_topology"),
        "success": ("tls_handshake_ok", "webhook_available", "error_rate_recovered"),
    },
}


def action_catalog_payload() -> list[dict[str, Any]]:
    return [
        {"id": key, **deepcopy(value), **deepcopy(ACTION_OPERATOR_GUIDANCE.get(key, {}))}
        for key, value in ACTION_CATALOG.items()
    ]


def _flatten_text(*values: Any) -> str:
    parts: list[str] = []

    def visit(value: Any, depth: int = 0):
        if depth > 6:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                if str(key).lower() not in {"token", "secret", "password", "authorization"}:
                    visit(item, depth + 1)
        elif isinstance(value, (list, tuple)):
            for item in value[:80]:
                visit(item, depth + 1)
        elif value is not None:
            parts.append(str(value))

    for value in values:
        visit(value)
    return " ".join(parts).lower()


def score_root_causes(alert: dict, diagnosis: dict, context: dict) -> list[dict[str, Any]]:
    """Rank runbooks with a transparent weighted evidence score.

    Alert/user text is weak evidence, status/Events are medium evidence, and
    logs/last termination details are strong evidence. The sigmoid keeps the
    reported confidence stable as the amount of evidence grows.
    """
    sources = [
        ("alert", _flatten_text(alert), 0.7),
        ("diagnosis", _flatten_text(diagnosis.get("root_cause"), diagnosis.get("signals")), 0.9),
        ("pod_status", _flatten_text(context.get("pods"), context.get("pod")), 1.25),
        ("events", _flatten_text(context.get("events")), 1.45),
        ("logs", _flatten_text(context.get("logs"), context.get("previous_logs"), context.get("diagnostics")), 1.8),
    ]
    decisive_text = _flatten_text(
        alert,
        diagnosis,
        context.get("events"),
        context.get("storage"),
        context.get("pod"),
        context.get("pods"),
        context.get("logs"),
        context.get("previous_logs"),
    )
    storage_binding_proven = any(term in decisive_text for term in (
        "unbound immediate persistentvolumeclaims",
        "no persistent volumes available",
        "persistentvolumeclaim is not bound",
        "persistentvolumeclaim pending",
    ))
    oom_proven = any(term in decisive_text for term in (
        "oomkilled",
        "exit code 137",
        "exitcode': 137",
        '"exitcode": 137',
        "last_terminated_reason': 'oomkilled",
        '"last_terminated_reason": "oomkilled',
    ))
    image_arch_proven = any(term in decisive_text for term in (
        "exec format error",
        "no matching manifest for linux/amd64",
        "no matching manifest for linux/arm64",
        "image architecture",
        "platform mismatch",
        "cannot execute binary file",
        "standard_init_linux.go",
    ))
    direct_storage_permission = any(term in decisive_text for term in (
        "permission denied",
        "operation not permitted",
        "read-only file system",
        "can't create directory",
        "cannot create directory",
        "mkdir:",
        " is not writable",
    ))
    indirect_write_path_failure = any(term in decisive_text for term in (
        "unable to open database file",
        "can't open database file",
        "cannot open database file",
        "could not open database file",
        "attempt to write a readonly database",
        "attempt to write a read-only database",
        "database is read-only",
        "failed to create lock file",
        "unable to create lock file",
        "failed to open pid file",
        "failed to create wal",
        "failed to create temporary file",
        "data directory is not writable",
        "paths_data",
    ))
    write_path_corroborated = any(term in decisive_text for term in (
        "volumemounts", "volume_mounts", "mount_path", "mountpath",
        "securitycontext", "security_context", "runasuser", "run_as_user",
        "fsgroup", "persistentvolumeclaim", "pvc_phase",
    ))
    storage_permission_proven = bool(
        direct_storage_permission
        or (indirect_write_path_failure and write_path_corroborated)
    )
    log_unavailable_proven = any(term in decisive_text for term in (
        "current_error",
        "previous_error",
        "previous log unavailable",
        "container not found",
        "pod does not exist",
        "waiting to start",
        "logs unavailable",
    ))
    ranked = []
    for runbook_id, runbook in RUNBOOKS.items():
        matches = []
        raw_score = 0.0
        for source, text, weight in sources:
            hit = [term for term in runbook["terms"] if term in text]
            if hit:
                contribution = weight * min(2.2, 1.0 + 0.28 * (len(hit) - 1))
                raw_score += contribution
                matches.append({"source": source, "terms": hit[:4], "weight": weight})
        # FailedScheduling is only the symptom here. An unbound PVC is a
        # deterministic storage root cause and must outrank generic scheduling.
        if runbook_id == "storage_mount" and storage_binding_proven:
            raw_score += 3.2
            matches.append({
                "source": "kubernetes_storage_state",
                "terms": ["pvc_unbound"],
                "weight": 3.2,
            })
        if runbook_id == "oom" and oom_proven:
            raw_score += 2.8
            matches.append({
                "source": "container_last_state",
                "terms": ["oomkilled_or_exit_137"],
                "weight": 2.8,
            })
        if runbook_id == "crash_unknown" and oom_proven:
            raw_score = max(0.0, raw_score - 1.4)
            matches.append({
                "source": "container_last_state",
                "terms": ["downgraded_by_oom_evidence"],
                "weight": -1.4,
            })
        if runbook_id == "image_architecture" and image_arch_proven:
            raw_score += 2.8
            matches.append({
                "source": "runtime_platform_state",
                "terms": ["exec_format_or_manifest_platform_mismatch"],
                "weight": 2.8,
            })
        if runbook_id == "crash_unknown" and image_arch_proven:
            raw_score = max(0.0, raw_score - 1.2)
            matches.append({
                "source": "runtime_platform_state",
                "terms": ["downgraded_by_architecture_evidence"],
                "weight": -1.2,
            })
        if runbook_id == "storage_permission" and storage_permission_proven:
            raw_score += 2.6
            matches.append({
                "source": "container_logs+kubernetes_yaml",
                "terms": [
                    "write_permission_denied"
                    if direct_storage_permission
                    else "application_write_path_error_correlated_with_mount_or_security_context"
                ],
                "weight": 2.6,
            })
        if runbook_id == "crash_unknown" and storage_permission_proven:
            raw_score = max(0.0, raw_score - 1.2)
            matches.append({
                "source": "container_logs",
                "terms": ["downgraded_by_storage_permission_evidence"],
                "weight": -1.2,
            })
        if runbook_id == "crash_unknown" and log_unavailable_proven and not storage_binding_proven:
            raw_score += 1.4
            matches.append({
                "source": "log_probe",
                "terms": ["logs_unavailable_need_diagnostic_recreate"],
                "weight": 1.4,
            })
        if matches:
            confidence = 1.0 / (1.0 + math.exp(-(raw_score - 1.65)))
            ranked.append({
                "id": runbook_id,
                "title": runbook["title"],
                "score": round(raw_score, 3),
                "confidence": round(min(0.99, confidence), 3),
                "matched_evidence": matches,
                "diagnostics": list(runbook["diagnostics"]),
                "success_criteria": list(runbook["success"]),
            })
    return sorted(ranked, key=lambda item: (-item["score"], item["id"]))


def _target(alert: dict, diagnosis: dict, context: dict) -> tuple[str, str, str, str, dict]:
    pods = (context.get("pods") or {}).get("pods", []) if isinstance(context.get("pods"), dict) else context.get("pods", [])
    pod = context.get("pod") or (pods[0] if pods else {}) or {}
    workload = pod.get("workload") or {}
    namespace = alert.get("namespace") or pod.get("namespace") or "default"
    workload_type = alert.get("workload_type") or workload.get("kind") or pod.get("workload_kind") or "Deployment"
    workload_name = alert.get("workload_name") or alert.get("deployment") or workload.get("name") or pod.get("workload_name") or ""
    pod_name = alert.get("pod") or pod.get("name") or ""
    return namespace, workload_type, workload_name, pod_name, pod


def _first_container(pod: dict) -> dict:
    containers = pod.get("containers") or []
    return next((item for item in containers if item.get("name")), {})


def _security_group_from_pod(pod: dict) -> int:
    """Prefer the workload runtime group over an existing, possibly wrong fsGroup."""
    for container in pod.get("containers", []) or []:
        sc = container.get("security_context") or container.get("securityContext") or {}
        for key in ("runAsGroup", "run_as_group", "runAsUser", "run_as_user"):
            value = sc.get(key)
            if isinstance(value, int) and value > 0:
                return value
    pod_sc = pod.get("security_context") or pod.get("securityContext") or {}
    for key in ("runAsGroup", "run_as_group", "runAsUser", "run_as_user", "fsGroup", "fs_group"):
        value = pod_sc.get(key)
        if isinstance(value, int) and value > 0:
            return value
    return 1000


def _container_patch_base(container_name: str, container: dict) -> dict[str, Any]:
    """Base fields required when using JSON merge patch on containers lists."""
    patch = {"name": container_name}
    image = str((container or {}).get("image") or "").strip()
    if image:
        patch["image"] = image
    return patch


def _startup_probe_patch(container: dict) -> dict[str, Any]:
    """Based on the existing probe, generate a valid startupProbe, to avoid submitting an invalid patch with no handler. patch. """
    handler_keys = ("httpGet", "tcpSocket", "exec", "grpc")
    source = (
        container.get("startupProbe")
        or container.get("startup_probe")
        or container.get("livenessProbe")
        or container.get("liveness_probe")
        or container.get("readinessProbe")
        or container.get("readiness_probe")
        or {}
    )
    if not isinstance(source, dict):
        source = {}
    handler = {key: deepcopy(source[key]) for key in handler_keys if source.get(key)}
    if handler:
        probe: dict[str, Any] = {
            **handler,
            "failureThreshold": max(30, int(source.get("failureThreshold") or source.get("failure_threshold") or 30)),
            "periodSeconds": max(1, int(source.get("periodSeconds") or source.get("period_seconds") or 10)),
        }
        for key in ("timeoutSeconds", "initialDelaySeconds", "successThreshold"):
            if source.get(key) is not None:
                probe[key] = source[key]
        return {"startupProbe": probe}
    return {
        "livenessProbe": {"initialDelaySeconds": max(60, int(os.getenv("AUTO_OPS_PROBE_INITIAL_DELAY_SECONDS", "60")))},
        "readinessProbe": {"initialDelaySeconds": max(30, int(os.getenv("AUTO_OPS_READINESS_INITIAL_DELAY_SECONDS", "30")))},
    }


def _memory_growth(value: str | None) -> str:
    value = str(value or "").strip()
    import re
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(Mi|Gi)", value, re.I)
    if not match:
        return os.getenv("AUTO_OPS_DEFAULT_MEMORY_LIMIT", "1Gi")
    original = float(match.group(1))
    unit = match.group(2)
    amount = original * float(os.getenv("AUTO_OPS_MEMORY_GROWTH_FACTOR", "1.5"))
    # For small containers, multiplying by only 1.5 is often still not enough; increase by at least 256Mi, to avoid repeatedly submitting invalid patch.
    if unit.lower() == "mi":
        amount = max(amount, original + float(os.getenv("AUTO_OPS_MIN_MEMORY_BUMP_MI", "256")))
    if unit.lower() == "gi":
        amount = min(amount, float(os.getenv("AUTO_OPS_MAX_MEMORY_GI", "8")))
    rendered = str(int(amount)) if amount.is_integer() else str(round(amount, 1))
    return rendered + unit


def _storage_evidence_items(context: dict) -> list[dict[str, Any]]:
    items = context.get("storage") or []
    if isinstance(items, dict):
        items = items.get("items") or items.get("storage") or []
    return [item for item in items if isinstance(item, dict)]


def _log_unavailable_evidence(context: dict) -> bool:
    text = _flatten_text(context.get("logs"), context.get("diagnostics"))
    return any(term in text for term in (
        "current_error",
        "previous_error",
        "previous log unavailable",
        "container not found",
        "not found",
        "pod does not exist",
        "waiting to start",
        "logs unavailable",
    ))


def _template_blocker_evidence(context: dict) -> bool:
    """Recreate the Pod only after first ruling out restart-unfixable template/external blocker evidence."""
    text = _flatten_text(
        context.get("events"),
        context.get("storage"),
        context.get("workload"),
        context.get("pod"),
        context.get("logs"),
    )
    blockers = (
        "imagepullbackoff", "errimagepull", "pull access denied", "unauthorized",
        "configmap", "secret not found", "persistentvolumeclaim", "unbound immediate",
        "no persistent volumes available", "failedmount", "failedattachvolume",
        "exceeded quota", "node affinity", "taint", "toleration",
    )
    return any(term in text for term in blockers)


def _first_storage_issue(context: dict) -> dict[str, Any]:
    for item in _storage_evidence_items(context):
        text = _flatten_text(item)
        if (
            item.get("error")
            or str(item.get("pvc_phase") or item.get("phase") or "").lower() in {"pending", "lost"}
            or (item.get("pvc") and not item.get("pv") and not item.get("volume_name"))
            or "not found" in text
            or "no persistent volumes available" in text
        ):
            return item
    return {}


def _storage_quantity(value: Any) -> str:
    text = str(value or "").strip()
    if text and len(text) <= 24:
        return text
    return os.getenv("AUTO_OPS_DEFAULT_PVC_SIZE", "10Gi")


def _storage_quantity_bytes(value: Any) -> float | None:
    text = str(value or "").strip()
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([KMGTPE]i?|)", text)
    if not match:
        return None
    number = float(match.group(1))
    suffix = match.group(2)
    binary = {"Ki": 1, "Mi": 2, "Gi": 3, "Ti": 4, "Pi": 5, "Ei": 6}
    decimal = {"K": 1, "M": 2, "G": 3, "T": 4, "P": 5, "E": 6}
    if suffix in binary:
        return number * (1024 ** binary[suffix])
    if suffix in decimal:
        return number * (1000 ** decimal[suffix])
    return number


def _apply_and_validate_pv_selector(manifest: dict[str, Any], selector: dict[str, Any]) -> bool:
    if not selector:
        return True
    metadata = manifest.setdefault("metadata", {})
    labels = metadata.setdefault("labels", {})
    if not isinstance(labels, dict):
        return False
    match_labels = selector.get("matchLabels") or {}
    if not isinstance(match_labels, dict):
        return False
    labels.update({str(key): str(value) for key, value in match_labels.items()})
    for expression in selector.get("matchExpressions") or []:
        if not isinstance(expression, dict):
            return False
        key = str(expression.get("key") or "")
        operator = str(expression.get("operator") or "")
        values = [str(value) for value in expression.get("values") or []]
        if operator == "In" and labels.get(key) not in values:
            return False
        if operator == "NotIn" and key in labels and labels.get(key) in values:
            return False
        if operator == "Exists" and key not in labels:
            return False
        if operator == "DoesNotExist" and key in labels:
            return False
        if operator not in {"In", "NotIn", "Exists", "DoesNotExist"}:
            return False
    return True


def _pvc_manifest(namespace: str, pvc_name: str, issue: dict[str, Any]) -> dict[str, Any]:
    storage_class = str(issue.get("storage_class") or os.getenv("AUTO_OPS_DEFAULT_STORAGE_CLASS", "")).strip()
    spec: dict[str, Any] = {
        "accessModes": issue.get("access_modes") or [os.getenv("AUTO_OPS_DEFAULT_PVC_ACCESS_MODE", "ReadWriteOnce")],
        "resources": {"requests": {"storage": _storage_quantity(issue.get("requested") or issue.get("storage"))}},
    }
    if storage_class:
        spec["storageClassName"] = storage_class
    return {
        "apiVersion": "v1",
        "kind": "PersistentVolumeClaim",
        "metadata": {
            "name": pvc_name,
            "namespace": namespace,
            "labels": {"app.kubernetes.io/managed-by": "opsforge"},
        },
        "spec": spec,
    }


def _static_pv_manifest(namespace: str, pvc_name: str, issue: dict[str, Any]) -> dict[str, Any]:
    provisioner = str(issue.get("storage_class_provisioner") or issue.get("provisioner") or "").strip()
    explicitly_static = bool(issue.get("static_provisioning")) or provisioner in {
        "kubernetes.io/no-provisioner",
        "no-provisioner",
    }
    if not explicitly_static:
        # A Pending PVC on a dynamic StorageClass is a CSI/provisioner,
        # capacity or topology incident. Missing provisioner evidence is also
        # insufficient to prove static provisioning. Creating a competing PV
        # can bind the claim to the wrong backend and is therefore forbidden.
        return {}
    requested = str(issue.get("requested") or issue.get("capacity") or "").strip()
    access_modes = issue.get("access_modes") or []
    volume_mode = str(issue.get("volume_mode") or "Filesystem")
    selector = issue.get("selector") or {}
    if (
        _storage_quantity_bytes(requested) is None
        or not isinstance(access_modes, list)
        or not access_modes
        or volume_mode not in {"Filesystem", "Block"}
        or not isinstance(selector, dict)
    ):
        return {}
    storage_class = str(issue.get("storage_class") or os.getenv("AUTO_OPS_STATIC_PV_STORAGE_CLASS", "")).strip()
    templates = _load_json_env("AUTO_OPS_STATIC_PV_TEMPLATES_JSON")
    selected_template = templates.get(storage_class) if isinstance(templates, dict) and storage_class else None
    raw_template = json.dumps(selected_template, ensure_ascii=False) if isinstance(selected_template, dict) else os.getenv("AUTO_OPS_STATIC_PV_TEMPLATE_JSON", "").strip()
    if raw_template:
        try:
            manifest = json.loads(raw_template)
            manifest.setdefault("metadata", {}).setdefault("name", f"pv-{namespace}-{pvc_name}")
            spec = manifest.setdefault("spec", {})
            spec["persistentVolumeReclaimPolicy"] = "Retain"
            spec["claimRef"] = {"namespace": namespace, "name": pvc_name}
            spec["storageClassName"] = storage_class
            spec["accessModes"] = access_modes
            spec["volumeMode"] = volume_mode
            capacity = str((spec.setdefault("capacity", {})).get("storage") or requested)
            if (
                _storage_quantity_bytes(capacity) is None
                or _storage_quantity_bytes(capacity) < _storage_quantity_bytes(requested)
            ):
                return {}
            spec["capacity"]["storage"] = capacity
            if not _apply_and_validate_pv_selector(manifest, selector):
                return {}
            return manifest
        except Exception:
            return {}
    nfs_server = os.getenv("AUTO_OPS_STATIC_PV_NFS_SERVER", "").strip()
    nfs_base = os.getenv("AUTO_OPS_STATIC_PV_NFS_BASE_PATH", "").strip().rstrip("/")
    allow_local = os.getenv("AUTO_OPS_ALLOW_LOCAL_STATIC_PV", "false").lower() in {"1", "true", "yes", "on"}
    cluster_id = str(issue.get("cluster_id") or issue.get("cluster") or "").strip()
    allowed_bases = _load_json_env("AUTO_OPS_HOSTPATH_BASE_PATHS_JSON")
    cluster_bases = allowed_bases.get(cluster_id) if isinstance(allowed_bases, dict) and cluster_id else None
    cluster_bases = [str(item).rstrip("/") for item in cluster_bases or [] if str(item).startswith("/")]
    legacy_e2e_base = os.getenv("AUTO_OPS_STATIC_PV_LOCAL_BASE_PATH", "").strip().rstrip("/")
    if allow_local and not cluster_id and legacy_e2e_base and not cluster_bases:
        # Backward-compatible local test path. Production clusters must use the
        # per-cluster AUTO_OPS_HOSTPATH_BASE_PATHS_JSON allowlist.
        cluster_bases = [legacy_e2e_base]
    local_base = (cluster_bases[0] if cluster_bases else "").rstrip("/")
    local_node = str(issue.get("node") or os.getenv("AUTO_OPS_STATIC_PV_LOCAL_NODE", "")).strip()
    local_path = str(issue.get("local_path") or issue.get("host_path") or "").strip()
    if not local_path and local_base:
        local_path = f"{local_base}/{namespace}/{pvc_name}"
    local_path_allowed = bool(
        local_path
        and any(local_path == base or local_path.startswith(f"{base}/") for base in cluster_bases)
    )
    local_path_ready = bool(
        issue.get("node_path_exists")
        or issue.get("host_path_creation_approved")
        or (not cluster_id and legacy_e2e_base)
    )
    if allow_local and local_path_allowed and local_path_ready and local_node:
        spec: dict[str, Any] = {
            "capacity": {"storage": requested},
            "accessModes": access_modes,
            "volumeMode": volume_mode,
            "persistentVolumeReclaimPolicy": "Retain",
            "claimRef": {"namespace": namespace, "name": pvc_name},
            "local": {"path": local_path},
            "nodeAffinity": {
                "required": {
                    "nodeSelectorTerms": [{
                        "matchExpressions": [{
                            "key": "kubernetes.io/hostname",
                            "operator": "In",
                            "values": [local_node],
                        }]
                    }]
                }
            },
        }
        spec["storageClassName"] = storage_class
        manifest = {
            "apiVersion": "v1",
            "kind": "PersistentVolume",
            "metadata": {
                "name": f"pv-{namespace}-{pvc_name}",
                "labels": {"app.kubernetes.io/managed-by": "opsforge", "opsforge.io/local-e2e": "true"},
            },
            "spec": spec,
        }
        return manifest if _apply_and_validate_pv_selector(manifest, selector) else {}
    if not nfs_server or not nfs_base:
        return {}
    spec: dict[str, Any] = {
        "capacity": {"storage": requested},
        "accessModes": access_modes,
        "volumeMode": volume_mode,
        "persistentVolumeReclaimPolicy": "Retain",
        "claimRef": {"namespace": namespace, "name": pvc_name},
        "nfs": {"server": nfs_server, "path": f"{nfs_base}/{namespace}/{pvc_name}"},
    }
    spec["storageClassName"] = storage_class
    manifest = {
        "apiVersion": "v1",
        "kind": "PersistentVolume",
        "metadata": {
            "name": f"pv-{namespace}-{pvc_name}",
            "labels": {"app.kubernetes.io/managed-by": "opsforge"},
        },
        "spec": spec,
    }
    return manifest if _apply_and_validate_pv_selector(manifest, selector) else {}


def _load_json_env(name: str) -> Any:
    raw = os.getenv(name, "").strip()
    if not raw:
        return {}
    try:
        import json
        return json.loads(raw)
    except Exception:
        return {}


def _extract_missing_configmap(context: dict) -> str:
    text = _flatten_text(context)
    patterns = [
        r'configmap\s+"([^"]+)"\s+not\s+found',
        r"configmap\s+'([^']+)'\s+not\s+found",
        r"configmap\s+([a-z0-9.-]+)\s+not\s+found",
        r"couldn't\s+find\s+key\s+[^ ]+\s+in\s+configmap\s+([a-z0-9.-]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            return match.group(1).strip()
    for ref in _config_refs_from_context(context).get("config_maps", []):
        if ref and ref.lower() in text and "not found" in text:
            return ref
    return ""


def _config_refs_from_context(context: dict) -> dict[str, list[str]]:
    refs = {"config_maps": [], "secrets": [], "service_accounts": []}

    def add(kind: str, value: Any):
        text = str(value or "").strip()
        if text and text not in refs[kind]:
            refs[kind].append(text)

    def visit_pod_spec(spec: dict):
        add("service_accounts", spec.get("serviceAccountName") or spec.get("service_account"))
        for volume in spec.get("volumes", []) or []:
            add("config_maps", ((volume.get("configMap") or {}).get("name")))
            add("secrets", ((volume.get("secret") or {}).get("secretName")))
        for container in spec.get("containers", []) or []:
            for item in container.get("envFrom", []) or []:
                add("config_maps", ((item.get("configMapRef") or {}).get("name")))
                add("secrets", ((item.get("secretRef") or {}).get("name")))
            for env in container.get("env", []) or []:
                ref = ((env.get("valueFrom") or {}).get("configMapKeyRef") or {})
                add("config_maps", ref.get("name"))
                sref = ((env.get("valueFrom") or {}).get("secretKeyRef") or {})
                add("secrets", sref.get("name"))

    pod = context.get("pod") or {}
    if pod:
        add("service_accounts", pod.get("service_account") or pod.get("serviceAccountName"))
        for volume in pod.get("volumes", []) or []:
            add("config_maps", volume.get("config_map"))
            add("secrets", volume.get("secret"))
    workload = context.get("workload") or {}
    spec = workload.get("spec") or {}
    template_spec = ((spec.get("template") or {}).get("spec") or {})
    if template_spec:
        visit_pod_spec(template_spec)
    diagnostics = context.get("diagnostics") or {}
    for key in ("workload", "pod"):
        value = diagnostics.get(key)
        if isinstance(value, dict):
            visit_pod_spec(((value.get("spec") or {}).get("template") or {}).get("spec") or value.get("spec") or {})
    return refs


def _configmap_manifest_from_template(namespace: str, name: str) -> dict[str, Any]:
    templates = _load_json_env("AUTO_OPS_CONFIGMAP_TEMPLATES_JSON")
    if not isinstance(templates, dict):
        return {}
    candidate = (
        templates.get(f"{namespace}/{name}")
        or templates.get(name)
        or ((templates.get(namespace) or {}).get(name) if isinstance(templates.get(namespace), dict) else None)
    )
    if not isinstance(candidate, dict):
        return {}
    manifest = deepcopy(candidate)
    if "data" in manifest or "binaryData" in manifest:
        manifest = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": name, "namespace": namespace, "labels": {"app.kubernetes.io/managed-by": "opsforge"}},
            **manifest,
        }
    manifest.setdefault("apiVersion", "v1")
    manifest.setdefault("kind", "ConfigMap")
    manifest.setdefault("metadata", {})
    manifest["metadata"]["name"] = name
    manifest["metadata"]["namespace"] = namespace
    manifest["metadata"].setdefault("labels", {})["app.kubernetes.io/managed-by"] = "opsforge"
    return manifest


def _workload_service_account(context: dict) -> str:
    refs = _config_refs_from_context(context)
    if refs["service_accounts"]:
        return refs["service_accounts"][0]
    pod = context.get("pod") or {}
    return str(pod.get("service_account") or pod.get("serviceAccountName") or "default").strip() or "default"


def _node_architecture(context: dict) -> str:
    node = context.get("node") or {}
    labels = node.get("labels") or node.get("metadata", {}).get("labels") or {}
    arch = labels.get("kubernetes.io/arch") or labels.get("beta.kubernetes.io/arch")
    text = _flatten_text(context.get("events"), context.get("logs"), context.get("pod"))
    if not arch:
        for candidate in ("amd64", "arm64", "arm", "ppc64le", "s390x"):
            if candidate in text:
                arch = candidate
                break
    return str(arch or "").strip().lower()


def _approved_image_replacement(namespace: str, workload_type: str, workload_name: str, container: dict, context: dict) -> str:
    """Return an operator-approved replacement image for image/platform faults.

    The LLM may identify the failure mode, but image replacement must come from
    release history or an explicit platform mapping. Supported env shape:

    AUTO_OPS_IMAGE_REPLACEMENTS_JSON='{
      "registry/app:arm64": "registry/app:amd64",
      "prod/Deployment/api": {"amd64": "registry/api:stable-amd64"},
      "prod/api": {"replacement": "registry/api:stable"}
    }'
    """
    image = str(container.get("image") or "").strip()
    if not image:
        return ""
    mappings = _load_json_env("AUTO_OPS_IMAGE_REPLACEMENTS_JSON") or _load_json_env("AUTO_OPS_IMAGE_ROLLBACK_MAP_JSON")
    if not isinstance(mappings, dict):
        return ""
    arch = _node_architecture(context)
    keys = [
        image,
        f"{namespace}/{workload_type}/{workload_name}",
        f"{namespace}/{workload_name}",
        workload_name,
    ]
    for key in keys:
        candidate = mappings.get(key)
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
        if isinstance(candidate, dict):
            for lookup in (arch, "replacement", "stable", "default", "image"):
                value = candidate.get(lookup)
                if isinstance(value, str) and value.strip():
                    return value.strip()
            string_values = [str(value).strip() for value in candidate.values() if isinstance(value, str) and value.strip()]
            unique_values = sorted(set(string_values))
            if len(unique_values) == 1:
                return unique_values[0]
    return ""


def build_remediation_plan(alert: dict, diagnosis: dict, context: dict) -> dict[str, Any]:
    hypotheses = score_root_causes(alert, diagnosis, context)
    namespace, workload_type, workload_name, pod_name, pod = _target(alert, diagnosis, context)
    primary = hypotheses[0] if hypotheses else None
    runbook_id = primary["id"] if primary else "unknown"
    container = _first_container(pod)
    container_name = container.get("name", "")
    changes: list[dict[str, Any]] = []
    patchable = workload_name and str(workload_type).lower() in {"deployment", "statefulset", "daemonset"}
    confidence = float((primary or {}).get("confidence") or 0.0)

    def workload_patch(patch: dict, reason: str):
        changes.append({
            "type": "patch_workload", "namespace": namespace, "workload_type": workload_type,
            "workload_name": workload_name, "patch": patch, "reason": reason,
            "runbook_id": runbook_id, **ACTION_CATALOG["patch_workload"],
        })

    if runbook_id == "storage_mount":
        issue = _first_storage_issue(context)
        issue_text = _flatten_text(issue)
        pvc_name = str(issue.get("pvc") or issue.get("pvc_name") or issue.get("claim") or "").strip()
        missing_pvc = bool(
            pvc_name
            and (
                issue.get("missing") is True
                or "not found" in issue_text
                or "404" in issue_text
                or "does not exist" in issue_text
            )
        )
        phase = str(issue.get("pvc_phase") or issue.get("phase") or "").lower()
        if missing_pvc:
            changes.append({
                "type": "create_pvc", "namespace": namespace, "pvc_name": pvc_name,
                "manifest": _pvc_manifest(namespace, pvc_name, issue),
                "reason": "Kubernetes API has confirmed that the Pod referenced PVC does not exist; create a storage-policy-constrained PVC, and wait for dynamic provisioning before verifying the Pod. ",
                "runbook_id": runbook_id, **ACTION_CATALOG["create_pvc"],
            })
        elif pvc_name and phase in {"pending", "lost"}:
            pv_manifest = _static_pv_manifest(namespace, pvc_name, issue)
            if pv_manifest:
                changes.append({
                    "type": "create_pv", "namespace": namespace, "pvc_name": pvc_name,
                    "manifest": pv_manifest,
                    "reason": "Kubernetes API has confirmed that the PVC is not bound, and the platform has an approved static storage template configured; create a pre-bound PV and verify PVC=Bound. ",
                    "runbook_id": runbook_id, **ACTION_CATALOG["create_pv"],
                })

    if primary and confidence >= 0.62 and patchable:
        if runbook_id == "oom" and container_name:
            resources = container.get("resources") or {}
            requests, limits = resources.get("requests") or {}, resources.get("limits") or {}
            workload_patch({"spec": {"template": {"spec": {"containers": [{
                **_container_patch_base(container_name, container),
                "resources": {
                    "requests": {"cpu": requests.get("cpu") or "100m", "memory": requests.get("memory") or "256Mi"},
                    "limits": {"cpu": limits.get("cpu") or "1", "memory": _memory_growth(limits.get("memory"))},
                },
            }]}}}}, "OOM evidence reached the execution threshold: raise the memory limit and keep the CPU constraint, then verify after the rollout whether OOM disappears.")
        elif runbook_id == "probe" and container_name:
            workload_patch({"spec": {"template": {"spec": {"containers": [{
                **_container_patch_base(container_name, container), **_startup_probe_patch(container)
            }]}}}}, "Probe/slow-start evidence reached the execution threshold: increase the startupProbe toleration window and verify Endpoint Ready. ")
        elif runbook_id == "storage_permission":
            # The correct fix for a permission error may be a wrong initContainer, readOnly , the
            # mount, the image user,CSI/NFS backend, or the application path. The deterministic engine only confirms the root-cause category,
            # the concrete action must come from live evidence + a matching Skill to generate it; never blanket-apply fsGroup.
            changes = []
            evidence_gap = "A dynamic Skill is needed to compare the failed path, runtime user, mounts,Workload template, and storage backend to generate the actual change."
        elif runbook_id == "storage_mount" and not changes:
            issue = _first_storage_issue(context)
            issue_text = _flatten_text(issue)
            pvc_name = str(issue.get("pvc") or issue.get("pvc_name") or issue.get("claim") or "").strip()
            if pvc_name and ("not found" in issue_text or "404" in issue_text or issue.get("missing") is True):
                changes.append({
                    "type": "create_pvc", "namespace": namespace, "pvc_name": pvc_name,
                    "manifest": _pvc_manifest(namespace, pvc_name, issue),
                    "reason": "Pod references a nonexistent PVC; first create the policy-constrained PVC, then wait for the storage plugin to provision dynamically and verify the Pod mount.",
                    "runbook_id": runbook_id, **ACTION_CATALOG["create_pvc"],
                })
            elif pvc_name and str(issue.get("pvc_phase") or issue.get("phase") or "").lower() in {"pending", "lost"}:
                pv_manifest = _static_pv_manifest(namespace, pvc_name, issue)
                if pv_manifest:
                    changes.append({
                        "type": "create_pv", "namespace": namespace, "pvc_name": pvc_name,
                        "manifest": pv_manifest,
                        "reason": "PVC already exists but is not bound to a PV, and the platform has a static PV template; create a pre-bound PV so that the PVC converges to Bound. ",
                        "runbook_id": runbook_id, **ACTION_CATALOG["create_pv"],
                    })
        elif runbook_id == "image_auth" and container_name:
            replacement_image = _approved_image_replacement(namespace, workload_type, workload_name, container, context)
            if replacement_image:
                changes.append({
                    "type": "rollback_workload", "namespace": namespace, "workload_type": workload_type,
                    "workload_name": workload_name,
                    "patch": {"spec": {"template": {"spec": {"containers": [{"name": container_name, "image": replacement_image}]}}}},
                    "reason": "Image pull failed and matched the approved image replacement mapping; replace with the stable image first, then verify whether the Pod has finished pulling and starting.",
                    "runbook_id": runbook_id, **ACTION_CATALOG["rollback_workload"],
                })
            secret_name = os.getenv("DEFAULT_IMAGE_PULL_SECRET", "").strip()
            if secret_name and not changes:
                workload_patch({"spec": {"template": {"spec": {"imagePullSecrets": [{"name": secret_name}]}}}},
                               f"Image authentication evidence is clear: inject the platform pre-configured imagePullSecret {secret_name}. ")
                service_account = _workload_service_account(context)
                if service_account:
                    changes.append({
                        "type": "patch_service_account", "namespace": namespace, "service_account": service_account,
                        "image_pull_secret": secret_name,
                        "patch": {"imagePullSecrets": [{"name": secret_name}]},
                        "reason": f"Bind the platform-approved image credential {secret_name} to ServiceAccount/{service_account}, ; afterwards, a Pod under the same account can also pull images.",
                        "runbook_id": runbook_id, **ACTION_CATALOG["patch_service_account"],
                    })
        elif runbook_id == "image_architecture" and container_name:
            previous_image = str(
                container.get("previous_image")
                or ((context.get("recent_changes") or {}).get("previous_image") if isinstance(context.get("recent_changes"), dict) else "")
                or _approved_image_replacement(namespace, workload_type, workload_name, container, context)
                or ""
            ).strip()
            if previous_image:
                changes.append({
                    "type": "rollback_workload", "namespace": namespace, "workload_type": workload_type,
                    "workload_name": workload_name,
                    "patch": {"spec": {"template": {"spec": {"containers": [{"name": container_name, "image": previous_image}]}}}},
                    "reason": "Evidence shows the image architecture or runtime platform mismatches the node; roll back/replace with a stable image from release history or the approved mapping, and verify the platform architecture matches.",
                    "runbook_id": runbook_id, **ACTION_CATALOG["rollback_workload"],
                })
        elif runbook_id == "config_missing":
            configmap_name = _extract_missing_configmap(context)
            manifest = _configmap_manifest_from_template(namespace, configmap_name) if configmap_name else {}
            if configmap_name and manifest:
                changes.append({
                    "type": "create_configmap", "namespace": namespace, "configmap_name": configmap_name,
                    "manifest": manifest,
                    "reason": f"Kubernetes events confirm ConfigMap/{configmap_name} is missing and the platform has an approved template; after restoring the configuration, verify Pod Ready. ",
                    "runbook_id": runbook_id, **ACTION_CATALOG["create_configmap"],
                })
        elif runbook_id == "cpu_saturation":
            current = int((context.get("workload") or {}).get("spec", {}).get("replicas") or 1)
            changes.append({
                "type": "scale_out", "namespace": namespace, "workload_type": workload_type,
                "workload_name": workload_name, "replicas": min(current + 1, int(os.getenv("MAX_PATCH_REPLICAS", "20"))),
                "patch": {"spec": {"replicas": min(current + 1, int(os.getenv("MAX_PATCH_REPLICAS", "20")))}},
                "reason": "CPU saturation evidence reached the execution threshold: add one replica first to restore capacity, then verify latency, error rate, and HPA. ",
                "runbook_id": runbook_id, **ACTION_CATALOG["scale_out"],
            })
        elif runbook_id == "rollout_regression" and container_name:
            previous_image = str(
                container.get("previous_image")
                or ((context.get("recent_changes") or {}).get("previous_image") if isinstance(context.get("recent_changes"), dict) else "")
                or ""
            ).strip()
            if previous_image:
                changes.append({
                    "type": "rollback_workload", "namespace": namespace, "workload_type": workload_type,
                    "workload_name": workload_name,
                    "patch": {"spec": {"template": {"spec": {"containers": [{"name": container_name, "image": previous_image}]}}}},
                    "reason": "The recent release strongly correlates with the incident timeline; roll back to the previous immutable image recorded in the evidence and verify business SLI. ",
                    "runbook_id": runbook_id, **ACTION_CATALOG["rollback_workload"],
                })
        elif runbook_id == "service_selector":
            service = context.get("service") or {}
            service_name = service.get("name") or ""
            selector = service.get("recommended_selector") or {}
            if service_name and selector:
                changes.append({
                    "type": "patch_service", "namespace": namespace, "service_name": service_name,
                    "selector": selector, "patch": {"spec": {"selector": selector}},
                    "reason": "Service selector is inconsistent with the healthy Workload labels; the evidence has been confirmed.",
                    "runbook_id": runbook_id, **ACTION_CATALOG["patch_service"],
                })
        elif runbook_id == "pdb_deadlock":
            pdb = context.get("pdb") or {}
            if pdb.get("name") and (pdb.get("recommended_max_unavailable") is not None):
                changes.append({
                    "type": "patch_pdb", "namespace": namespace, "pdb_name": pdb.get("name"),
                    "patch": {"spec": {"maxUnavailable": pdb.get("recommended_max_unavailable")}},
                    "reason": "PDB and the replica count form an eviction deadlock; the candidate value was computed from the available-replica budget.",
                    "runbook_id": runbook_id, **ACTION_CATALOG["patch_pdb"],
                })
    if primary and confidence >= 0.72 and not changes and runbook_id == "node_pressure":
        node_name = pod.get("node") or pod.get("node_name") or ""
        if node_name:
            changes.append({
                "type": "cordon_node", "node_name": node_name, "patch": {"spec": {"unschedulable": True}},
                "reason": "Node pressure evidence is strong: cordon the node first to prevent new Pod scheduling; this action requires manual approval.",
                "runbook_id": runbook_id, **ACTION_CATALOG["cordon_node"],
            })
    diagnostic_recreate_needed = (
        runbook_id == "crash_unknown"
        and _log_unavailable_evidence(context)
        and not _template_blocker_evidence(context)
    )
    if primary and not changes and pod_name and (
        (confidence >= 0.72 and runbook_id in {"crash_unknown", "dns_cni"})
        or (confidence >= 0.55 and diagnostic_recreate_needed)
    ):
        changes.append({
            "type": "recreate_pod", "namespace": namespace, "pod_name": pod_name,
            "workload_type": workload_type, "workload_name": workload_name,
            "reason": (
                "The log probe is unavailable and none of the template-level blockers such as PVC/image/ConfigMap/scheduling, or similar template-level blockers, was detected;"
                "perform a diagnostic recreation of the single controller-managed unhealthy Pod, , then re-collect the current/previous logs, Events and Ready state."
                if diagnostic_recreate_needed else
                "Root-cause forensics are complete but no template-level safe patch; ; recreate the single controller-managed unhealthy Pod to rule out node/sandbox transient faults."
            ),
            "runbook_id": runbook_id, **ACTION_CATALOG["recreate_pod"],
        })

    diagnostics = list((primary or {}).get("diagnostics") or ["current_logs", "previous_logs", "events", "workload_spec", "service_endpoints", "storage_chain"])
    steps = [
        {"id": probe, "title": diagnostic_title(probe), "description": diagnostic_description(probe), "status": "pending"}
        for probe in diagnostics
    ]
    evidence_gap = (
        "A dynamic Skill is needed to compare the failed path, runtime user, mounts,Workload template, and storage backend to generate the actual change."
        if runbook_id == "storage_permission" and not changes
        else "" if changes
        else "There is not strong enough root-cause evidence, target Workload state, or rollback patch evidence to prove that directly modifying the template is safer than continuing diagnosis."
    )
    if not changes and runbook_id == "storage_mount":
        issue = _first_storage_issue(context)
        pvc_name = str(issue.get("pvc") or issue.get("pvc_name") or issue.get("claim") or "").strip()
        if pvc_name and str(issue.get("pvc_phase") or issue.get("phase") or "").lower() in {"pending", "lost"}:
            provisioner = str(issue.get("storage_class_provisioner") or issue.get("provisioner") or "").strip()
            explicitly_static = bool(issue.get("static_provisioning")) or provisioner in {
                "kubernetes.io/no-provisioner",
                "no-provisioner",
            }
            if not explicitly_static:
                evidence_gap = (
                    f"PVC {namespace}/{pvc_name} 's provisioner={provisioner or 'unconfirmed'}; "
                    "first confirm the StorageClass provisioning mode. In dynamic mode, fix CSI controller/node, , capacity, or topology;"
                    "with incomplete evidence, it is forbidden to create a competing static PV. "
                )
            else:
                evidence_gap = (
                    f"PVC {namespace}/{pvc_name} is not bound to a PV, but the platform has not configured the StorageClass 's "
                    "AUTO_OPS_STATIC_PV_TEMPLATES_JSON/AUTO_OPS_STATIC_PV_TEMPLATE_JSON/NFS approved parameters,"
                    "or the local path does not satisfy the cluster allowlist, , target node, and directory existence conditions, so it is not safe to create a static PV. "
                )
    if not changes and runbook_id == "config_missing":
        configmap_name = _extract_missing_configmap(context)
        if configmap_name:
            evidence_gap = (
                f"ConfigMap {namespace}/{configmap_name} missing has been matched by events, but the platform has no configured "
                "AUTO_OPS_CONFIGMAP_TEMPLATES_JSON template for it; record an approved configuration template first, then perform the recovery."
            )
    if not changes and runbook_id == "image_architecture":
        evidence_gap = (
            "Matched image architecture/runtime platform mismatch evidence, but no previous stable image or approved image mapping was read."
            "Please retain the revision/image digest, in release governance, or in the knowledge base/Skill , register the application's amd64/arm64 image mapping."
        )
    return {
        "engine": "EvidenceRunbookEngine/v1",
        "runbook_id": runbook_id,
        "hypotheses": hypotheses[:5],
        "diagnostic_actions": diagnostics,
        "steps": steps,
        "changes": changes,
        "target": {
            "namespace": namespace, "workload_type": workload_type, "workload_name": workload_name, "pod_name": pod_name,
        },
        "decision": "ready_for_approval" if changes else "evidence_collection_required",
        "evidence_gap": evidence_gap,
        "reason": (
            "There are remediation candidates that meet the evidence threshold and pass the action allowlist."
            if changes else
            "Current evidence is insufficient to prove that any single change is better than the alternatives; run the diagnostic probes first, and re-planning will happen automatically afterwards."
        ),
        "success_criteria": list((primary or {}).get("success_criteria") or ["pod_ready", "business_probe_ok"]),
        "action_catalog": action_catalog_payload(),
    }


def diagnostic_title(probe: str) -> str:
    return {
        "current_logs": "Read Current Container Logs", "previous_logs": "Read Previous Exit Logs", "events": "Analyze Kubernetes Events",
        "workload_spec": "Cross-check Workload template", "pod_metrics": "Check Pod resource metrics", "node_pressure": "Check Node Pressure",
        "node_conditions": "Check Node Health Conditions", "node_capacity": "Cross-check Node Capacity", "system_pods": "Check Node System Components",
        "service_endpoints": "Cross-check Service and Endpoint", "dns": "Verify DNS resolution chain", "network_policy": "Analyze NetworkPolicy",
        "mesh_routes": "Check Service Mesh routes", "dependency_topology": "Trace CMDB dependency chain", "storage_chain": "Check PVC/PV/StorageClass",
        "node_storage": "Check Node and CSI storage", "csi_status": "Check CSI component status", "pod_security_context": "Cross-check Runtime User and Volume Permissions",
        "image_pull_secrets": "Cross-check Image Credential References", "registry_connectivity": "Verify Image Registry Connectivity", "scheduler_constraints": "Analyze Scheduling Constraints",
        "node_labels": "Cross-check Node Labels", "quota": "Check ResourceQuota", "pvc_binding": "Check PVC binding", "hpa": "Check HPA status",
        "traffic_baseline": "Compare Traffic Baseline", "dependency_latency": "Analyze Dependency Latency", "cni_events": "Analyze CNI events",
        "recent_changes": "Correlate Recent Changes", "workload_spec": "Cross-check Workload template", "registry_connectivity": "Verify Image Registry Connectivity",
        "pdb_state": "Check PodDisruptionBudget", "certificate_chain": "Verify Certificate Chain and Validity",
        "webhook_status": "Check Admission Webhook", "hpa": "Check HPA status", "config_ref_exists": "Check Whether Configuration References Exist",
    }.get(probe, probe.replace("_", " ").title())


def diagnostic_description(probe: str) -> str:
    return {
        "current_logs": "Read the target Pod container's current logs and extract error stacks, timeouts, and dependency failures.",
        "previous_logs": "Read --previous logs, exit codes, and lastState, distinguishing OOM, crashes, and probe kills.",
        "events": "Aggregate scheduling, image, mount, probe, and sandbox events along the timeline.",
        "workload_spec": "Read the real template and check the image, resources, probes, environment variable references, scheduling, and security context.",
        "service_endpoints": "Cross-check selector, EndpointSlice and Ready endpoint, to identify traffic black holes.",
        "storage_chain": "Follow Pod volume -> PVC -> PV -> StorageClass/CSI to check binding, capacity, and permissions.",
        "scheduler_constraints": "Cross-reference requests, quota, affinity, taint/toleration and topology spread. ",
        "dependency_topology": "Combine CMDB/Kafka/database call relationships to assess upstream and downstream impact.",
        "recent_changes": "Correlate Deployment revision, image digests,ConfigMap versions, and the incident start time to determine whether a rollback is needed.",
        "pdb_state": "Cross-check expectedPods, currentHealthy, disruptionsAllowed and Workload replica count to identify eviction deadlocks.",
        "quota": "Cross-check ResourceQuota, LimitRange, requests/limits and admission failure events.",
        "config_ref_exists": "Read Workload referenced ConfigMap/Secret names, and confirm missing objects and approved recovery templates.",
        "certificate_chain": "Read the certificate validity period,SAN, issuer trust chain, without exporting private keys.",
        "webhook_status": "Check Webhook Service, Endpoint, CABundle, failurePolicy and timeout events.",
    }.get(probe, f"Run {diagnostic_title(probe)}, and use the result as evidence for the next round of root-cause scoring.")


def validate_change(change: dict) -> tuple[bool, str]:
    action = str(change.get("type") or "")
    if action not in ACTION_CATALOG:
        return False, f"unsupported remediation action: {action}"
    if ACTION_CATALOG[action]["risk"] == "high" and not change.get("human_approved"):
        return False, f"{action} is high risk and requires explicit human approval"
    return True, ""
