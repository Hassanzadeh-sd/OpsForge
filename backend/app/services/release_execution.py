"""Conversion service from release governance to ops tasks. 

This module only converts approved releases into unified OpsJob plans and does not access Kubernetes directly. 
Real changes are still executed by the ops state machine and the MCP/Rancher execution layer, so releases, AI inspections, and
SRE Runs share the same set of gates, progress tracking, cancellation, and recovery verification capabilities. 
"""

from __future__ import annotations

import copy
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import HTTPException


EnqueueOpsJob = Callable[..., Awaitable[dict[str, Any]]]


async def submit_release_job(
    release: dict[str, Any],
    actor: str,
    enqueue_ops_job: EnqueueOpsJob,
) -> dict[str, Any]:
    """Convert a human-approved release request into a controlled ops plan. """
    patch = copy.deepcopy(release.get("patch") or {})
    if release.get("image") and not release.get("manifest"):
        patch = {
            "spec": {"template": {"spec": {"containers": [{
                "name": release.get("container_name"),
                "image": release.get("image"),
            }]}}},
        }

    cluster_id = str(release.get("cluster") or "local")
    source = "rancher" if cluster_id not in {"local", "local-cluster", ""} else "release-api"
    is_new_workload = release.get("release_mode") == "new"
    is_emergency = release.get("change_channel") == "emergency_recovery"
    emergency_action = str(release.get("emergency_action") or "")
    progressive_command = str(release.get("progressive_command") or "start")
    progressive_release = bool(
        not is_new_workload
        and not is_emergency
        and str(release.get("workload_kind") or "Deployment") == "Deployment"
    )

    if progressive_command in {"promote", "abort"}:
        release_change = {
            "type": (
                "promote_progressive_rollout"
                if progressive_command == "promote"
                else "abort_progressive_rollout"
            ),
            "namespace": release.get("namespace") or "default",
            "workload_type": "Deployment",
            "workload_name": release.get("workload_name"),
            "rollout_name": release.get("rollout_name"),
            "release_id": release.get("id"),
            "reason": (
                f"release={release.get('id')} progressive_command={progressive_command} "
                f"approved_by={release.get('approved_by', 'unknown')}"
            ),
        }
    elif is_new_workload:
        release_change = {
            "type": "create_workload",
            "namespace": release.get("namespace") or "default",
            "workload_type": release.get("workload_kind") or "Deployment",
            "workload_name": release.get("workload_name"),
            "manifest": release.get("manifest") or {},
            "reason": f"release={release.get('id')} approved_by={release.get('approved_by', 'unknown')}",
        }
    elif is_emergency and emergency_action == "restart_component":
        release_change = {
            "type": "restart",
            "namespace": release.get("namespace") or "default",
            "workload_type": release.get("workload_kind") or "Deployment",
            "workload_name": release.get("workload_name"),
            "patch": {"spec": {"template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": "<now>"}}}}},
            "reason": f"emergency restart release={release.get('id')} approved_by={release.get('approved_by', 'unknown')}",
        }
    elif progressive_release:
        release_change = {
            "type": "progressive_rollout",
            "namespace": release.get("namespace") or "default",
            "workload_type": "Deployment",
            "workload_name": release.get("workload_name"),
            "patch": patch,
            "release": {
                key: copy.deepcopy(release.get(key))
                for key in (
                    "id", "service", "cluster", "namespace", "workload_kind",
                    "workload_name", "container_name", "image", "patch", "gate",
                    "error_budget", "analysis_interval_seconds", "analysis_count",
                    "error_rate_promql", "latency_p99_promql",
                    "max_error_rate", "max_p99_latency_ms",
                )
            },
            "reason": (
                f"release={release.get('id')} approved_by={release.get('approved_by', 'unknown')} "
                "engine=ArgoRolloutsCanary/v1"
            ),
        }
    else:
        release_change = {
            "type": "patch_workload",
            "namespace": release.get("namespace") or "default",
            "workload_type": release.get("workload_kind") or "Deployment",
            "workload_name": release.get("workload_name"),
            "patch": patch,
            "reason": f"release={release.get('id')} approved_by={release.get('approved_by', 'unknown')}",
        }

    if (
        progressive_command not in {"promote", "abort"}
        and not is_new_workload
        and not patch
        and not (is_emergency and emergency_action == "restart_component")
    ):
        raise HTTPException(status_code=422, detail="The release request is missing image or patch; a Kubernetes change cannot be generated")
    if is_new_workload and not release.get("manifest"):
        raise HTTPException(status_code=422, detail="The new release is missing a validated manifest")

    plan = {
        "id": f"release-{release.get('id')}",
        "title": f"Emergency fix {release.get('service')}" if is_emergency else f"Controlled release {release.get('service')}",
        "service": release.get("service"),
        "change_class": "emergency_recovery" if is_emergency else "application_release",
        "cluster": cluster_id,
        "cluster_id": cluster_id,
        "namespace": release.get("namespace") or "default",
        "source": source,
        "target": f"{release.get('workload_kind')}/{release.get('workload_name')}",
        "summary": (
            release.get("emergency_reason") or release.get("change_summary") or "Emergency fix change to restore stability. "
            if is_emergency else
            release.get("change_summary") or "Application release that passed the SLO error budget and change risk gates. "
        ),
        "steps": [
            {"id": "workload_spec", "title": "Read the pre-release state", "description": "Record the current image, Workload generation, Pod Ready, and Events. "},
            {
                "id": "release_gate",
                "title": "Re-check the SLO and the emergency channel",
                "description": "Confirm that this action is only for restoring stability, and save the error budget waiver and approval evidence. " if is_emergency else "Recompute the budget before execution to prevent stability from degrading after approval. ",
            },
            {"id": "dependency_topology", "title": "Verify the topology impact", "description": "Save the critical dependency and blast radius evidence. "},
        ],
        "changes": [release_change],
        "success_criteria": (
            ["Previous stable ReplicaSet Ready", "New version traffic has been drained", "Workload available replicas restored"]
            if progressive_command == "abort" else
            ["The new version becomes the stableRS", "All new Pods Ready", "Error rate and latency did not breach SLO thresholds"]
            if progressive_command == "promote" else
            [
                "AnalysisRun succeeded for every canary batch",
                "Ready/Available replicas remain converged",
                "Stop at the manual promotion point after reaching the maximum canary percentage approved by the algorithm",
            ]
            if progressive_release else
            ["New Pods Ready", "Workload rollout completed", "Error rate and latency did not breach SLO thresholds"]
        ),
        "requires_confirmation": True,
        "high_risk_confirmed": bool(release.get("approved_by")),
        "release_id": release.get("id"),
        "release_gate_snapshot": release.get("gate"),
        "emergency_audit": release.get("emergency_audit") or {},
        "skill_execution_exempt": bool(progressive_release or progressive_command in {"promote", "abort"}),
        "skill_execution_exempt_reason": (
            "Application releases are constrained by SLO/Error Budget/Blast Radius gates and Argo Rollouts AnalysisRun, "
            "and do not belong to fault remediation Skill routing. "
            if progressive_release or progressive_command in {"promote", "abort"} else ""
        ),
        "progressive_delivery": {
            "enabled": bool(progressive_release or progressive_command in {"promote", "abort"}),
            "engine": "ArgoRolloutsCanary/v1",
            "command": progressive_command,
            "manual_full_promotion": True,
        },
    }
    if progressive_command == "promote":
        plan["title"] = f"Approve full promotion {release.get('service')}"
        plan["summary"] = "Canary metrics have passed; after re-checking the error budget, the operator approves full promotion of the new version. "
    elif progressive_command == "abort":
        plan["title"] = f"Abort canary release {release.get('service')}"
        plan["summary"] = "Stop the new version from spreading further and restore the previous stable ReplicaSet. "
    return await enqueue_ops_job(plan, actor, autonomous=False, confirmed=True)
