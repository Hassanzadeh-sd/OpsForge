"""
SRE Graph — Core Orchestration Engine (Localized Edition)

Changes: 
  - Uses a local LLM (Ollama/vLLM/LocalAI) for AI diagnosis, replacing rule matching
  - Uses self-hosted LangFuse for full-chain tracing
  - Calls k8s-mcp-server through an MCP client (no more fake data)
  - Certificate verification is controlled by OUTBOUND_VERIFY_SSL; enable it in production and configure the enterprise CA
"""
import asyncio
import os
import json
import uuid
import traceback
from typing import TypedDict, Any, Literal

import httpx
from dotenv import load_dotenv
from langgraph.graph import StateGraph, END

from agents.aiops_observability import (
    end_observation,
    estimate_llm_cost_usd,
    flush as flush_observability,
    langfuse_status,
    new_trace_id,
    observation_id,
    quality_score_from_diagnosis,
    redact_sensitive as _redact_sensitive,
    score_observation,
    start_generation,
    start_span,
    start_trace,
    update_trace,
)
from agents.llm_client import get_llm
from agents.remediation_engine import ACTION_CATALOG, build_remediation_plan, expert_steps_from_diagnosis
from backend.app.services.log_evidence import triage_kubernetes_logs

load_dotenv()

# ============================================================
# 内部服务地址
# ============================================================
HEALING_AGENT_URL = os.getenv("HEALING_AGENT_URL", "http://localhost:8101/a2a/tasks")
INCIDENT_AGENT_URL = os.getenv("INCIDENT_AGENT_URL", "http://localhost:8102/a2a/tasks")
POSTMORTEM_AGENT_URL = os.getenv("POSTMORTEM_AGENT_URL", "http://localhost:8103/a2a/tasks")

# MCP Server 地址 (本地可以是 stdio, K8s 内可以是 SSE 端点)
# 这里 HTTP 模式方便 K8s Service 调用
MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", "http://localhost:8105/mcp")

# ============================================================
# 私有网络 http 客户端 (关闭证书验证, 适配自签证书环境)
# ============================================================
def _http_client(timeout: int = 30) -> httpx.AsyncClient:
    verify = os.getenv("OUTBOUND_VERIFY_SSL", "true").lower() in {"1", "true", "yes", "on"}
    return httpx.AsyncClient(timeout=timeout, verify=verify)


def _mcp_tools_url() -> str:
    base = MCP_SERVER_URL.rstrip("/")
    if base.endswith("/mcp"):
        return base + "/tools/call"
    return base + "/mcp/tools/call"


# ============================================================
# State
# ============================================================
class SREState(TypedDict, total=False):
    alert: dict[str, Any]
    model_profile_id: str
    model_profile_override: dict[str, Any]
    k8s_context: dict[str, Any]
    operator_skills: list[dict[str, Any]]
    diagnosis: dict[str, Any]
    decision: dict[str, Any]
    remediation: dict[str, Any]
    incident: dict[str, Any]
    postmortem: dict[str, Any]
    observability: dict[str, Any]
    final_answer: str


SUPPORTED_ACTIONS = set(ACTION_CATALOG) | {"execute_plan", "investigate"}
_TRACE_CACHE: dict[str, Any] = {}


def _alert_scope(alert: dict[str, Any]) -> dict[str, str]:
    cluster_id = str(alert.get("cluster_id") or alert.get("cluster") or "local-cluster")
    cluster = str(alert.get("cluster") or cluster_id)
    namespace = str(alert.get("namespace") or "default")
    workload = str(alert.get("deployment") or alert.get("workload_name") or alert.get("pod") or "scope")
    workload_type = str(alert.get("workload_type") or "Workload")
    return {
        "cluster": cluster,
        "cluster_id": cluster_id,
        "namespace": namespace,
        "workload": workload,
        "workload_type": workload_type,
    }


def _pod_matches_workload(pod: dict[str, Any], workload_name: str) -> bool:
    workload_name = str(workload_name or "").strip()
    if not workload_name:
        return True
    workload = pod.get("workload") or {}
    return (
        workload_name in {str(pod.get("workload_name") or ""), str(workload.get("name") or "")}
        or str(pod.get("name") or "").startswith(f"{workload_name}-")
    )


def _pod_evidence_priority(pod: dict[str, Any]) -> tuple[int, int, str]:
    state_text = " ".join(
        " ".join([
            str(container.get("state", "")),
            str(container.get("reason", "")),
            str((container.get("state_detail") or {}).get("reason", "")),
            str((container.get("state_detail") or {}).get("message", "")),
        ])
        for container in pod.get("containers", [])
    ).lower()
    score = 0
    if any(term in state_text for term in ("crashloopbackoff", "oomkilled", "back-off", "error")):
        score += 500
    if any(term in state_text for term in ("imagepullbackoff", "errimagepull", "pull access denied")):
        score += 480
    if any(term in state_text for term in ("failedmount", "persistentvolumeclaim", "permission denied")):
        score += 460
    if str(pod.get("phase") or "") == "Pending":
        score += 240
    if not pod.get("ready"):
        score += 120
    restart_count = int(pod.get("restart_count") or 0)
    score += min(120, restart_count * 10)
    if pod.get("completed"):
        score -= 1000
    return score, restart_count, str(pod.get("name") or "")


def _select_evidence_pod(
    pods: list[dict[str, Any]],
    *,
    workload_name: str = "",
    requested_pod: str = "",
) -> dict[str, Any] | None:
    requested_pod = str(requested_pod or "").strip()
    if requested_pod:
        return next((pod for pod in pods if requested_pod == str(pod.get("name") or "")), None)
    matches = [pod for pod in pods if _pod_matches_workload(pod, workload_name)]
    if not matches:
        return None
    matches.sort(key=_pod_evidence_priority, reverse=True)
    return matches[0]


def _ensure_trace(state: SREState, stage: str) -> tuple[Any, dict[str, Any]]:
    alert = state.get("alert") or {}
    scope = _alert_scope(alert)
    observability = dict(state.get("observability") or {})
    trace_id = observability.get("trace_id") or new_trace_id("sre")
    session_id = observability.get("session_id") or (
        f"sre:{scope['cluster_id']}:{scope['namespace']}:{scope['workload']}:{alert.get('alert_name') or 'chat'}"
    )
    observability.update({
        "trace_id": trace_id,
        "session_id": session_id,
        "stage": stage,
        "langfuse": langfuse_status(),
    })
    trace = _TRACE_CACHE.get(trace_id)
    if trace is None:
        trace = start_trace(
            "opsforge.sre.workflow",
            trace_id=trace_id,
            user_id=str(alert.get("user_id") or alert.get("operator") or "opsforge-operator"),
            session_id=session_id,
            input={"alert": alert, "scope": scope},
            metadata={
                **scope,
                "alert_name": alert.get("alert_name"),
                "severity": alert.get("severity"),
                "model_profile_id": state.get("model_profile_id") or alert.get("model_profile_id"),
                "workflow": "sre_graph",
                "created_at": observability.get("created_at") or trace_id,
            },
            tags=["opsforge", "aiops", "sre", str(alert.get("severity") or "P2")],
        )
        _TRACE_CACHE[trace_id] = trace
    return trace, observability


def _extract_json_object(content: str) -> dict[str, Any]:
    content = content.strip()
    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
        content = content.strip()

    try:
        return json.loads(content)
    except json.JSONDecodeError:
        start = content.find("{")
        end = content.rfind("}")
        if start >= 0 and end > start:
            return json.loads(content[start : end + 1])
        raise


def _policy_action(alert: dict[str, Any], diagnosis: dict[str, Any]) -> tuple[str, str]:
    """Deterministic AIOps guardrail for remediable alert classes."""
    alert_name = str(alert.get("alert_name") or "").lower()
    summary = str(alert.get("summary") or alert.get("description") or "").lower()
    root_cause = str(diagnosis.get("root_cause") or "").lower()
    signal_text = " ".join(
        str(item.get("finding", item)) if isinstance(item, dict) else str(item)
        for item in diagnosis.get("signals", [])
    ).lower()
    corpus = " ".join([alert_name, summary, root_cause, signal_text])

    if any(k in corpus for k in ["oomkilled", "out of memory", "insufficient memory", "out of memory"]):
        return "patch_workload", "policy: OOM evidence prefers resource patch over restart"

    if any(k in corpus for k in ["probe failed", "liveness", "readiness", "startup probe", "probe"]):
        return "patch_workload", "policy: probe evidence prefers workload probe tuning"

    if any(k in corpus for k in ["permission denied", "failedmount", "mountvolume", "read-only file system", "insufficient permissions", "mount failure"]):
        return "patch_workload", "policy: storage/config evidence prefers workload securityContext patch"

    if any(k in corpus for k in ["imagepullbackoff", "errimagepull", "pull access denied", "manifest unknown"]):
        return "observe", "policy: image pull failures need registry/tag/secret evidence before mutation"

    if any(k in corpus for k in ["crashloop", "crash looping", "container crashes repeatedly", "repeated restarts"]):
        return "observe", "policy: generic crashloop requires evidence-specific plan before mutation"

    if any(k in corpus for k in ["highcpu", "cpu usage", "cpu usage", "high cpu", "highcpu"]):
        return "scale_out", "policy: high cpu capacity alert"

    if any(k in corpus for k in ["pending", "unschedulable", "insufficient", "node affinity", "taint"]):
        return "observe", "policy: scheduling issue requires investigation"

    return "observe", "policy: no safe deterministic remediation"


# ============================================================
# MCP Tool 调用 (替代原来的 fake 函数)
# ============================================================
async def mcp_call_tool(tool_name: str, arguments: dict) -> dict:
    """
    Calls the tool of the local MCP Server over HTTP. 
    If the MCP Server is unavailable, falls back to calling the K8s API directly. 
    """
    try:
        headers = {}
        internal_key = os.getenv("INTERNAL_API_KEY", "").strip()
        if internal_key:
            headers["X-Internal-API-Key"] = internal_key
        async with _http_client() as client:
            resp = await client.post(
                _mcp_tools_url(),
                json={"tool": tool_name, "arguments": arguments},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        # Fallback: 直接 import k8s_mcp_server 的 function (同进程调用)
        from mcp_servers.k8s_mcp_server import (
            list_pods,
            get_pod_events,
            get_pod_logs,
            get_pod_diagnostics,
        )

        tool_map = {
            "list_pods": list_pods,
            "get_pod_events": get_pod_events,
            "get_pod_logs": get_pod_logs,
            "get_pod_diagnostics": get_pod_diagnostics,
        }

        fn = tool_map.get(tool_name)
        if fn is None:
            raise ValueError(f"Unknown MCP tool: {tool_name}; http_error={e}")
        result = fn(**arguments)
        if isinstance(result, dict) and result.get("error"):
            result["mcp_http_error"] = str(e)
        return result


# ============================================================
# Graph Nodes
# ============================================================
async def collect_context(state: SREState) -> SREState:
    alert = state["alert"]
    trace, observability = _ensure_trace(state, "collect_context")
    node_span = start_span(
        trace,
        "01.collect_context",
        input={"alert": alert},
        metadata={"node": "collect_context", "purpose": "collect K8s/Rancher/MCP evidence"},
    )
    provided = state.get("k8s_context") or {}
    if provided.get("source") in {"rancher", "kubeconfig"} and (provided.get("pod") or provided.get("pods")):
        end_observation(node_span, output={"source": provided.get("source"), "context": provided})
        return {**state, "k8s_context": provided, "observability": observability}
    namespace = alert.get("namespace", "default")
    deployment = alert.get("deployment") or alert.get("workload_name") or ""
    requested_pod = alert.get("pod") or ""

    # Step 1: 获取 Pods
    span = start_span(
        trace,
        "tool.mcp.list_pods",
        input={"namespace": namespace},
        metadata={"tool": "list_pods", "stage": "evidence"},
    )
    pods_data = await mcp_call_tool("list_pods", {"namespace": namespace})

    end_observation(span, output=pods_data, metadata={"pods_count": len(pods_data.get("pods", []))})

    # Step 2: select the actual target and collect bounded deep evidence.
    context_data = {"pods": pods_data, "events": {}, "diagnostics": {}}

    selected_pod = _select_evidence_pod(
        pods_data.get("pods", []),
        workload_name=deployment,
        requested_pod=requested_pod,
    ) if (requested_pod or deployment) else None
    if selected_pod and selected_pod.get("name"):
        name = selected_pod["name"]
        span2 = start_span(
            trace,
            "tool.mcp.get_pod_diagnostics",
            input={"namespace": namespace, "pod_name": name, "tail_lines": 160},
            metadata={"tool": "get_pod_diagnostics", "target": name},
        )
        diagnostics = await mcp_call_tool(
            "get_pod_diagnostics",
            {"namespace": namespace, "pod_name": name, "tail_lines": 160},
        )
        end_observation(span2, output=diagnostics, metadata={"events_count": len(diagnostics.get("events", []))})
        context_data["pod"] = diagnostics.get("pod") or selected_pod
        context_data["events"] = {"events": diagnostics.get("events", [])}
        context_data["logs"] = diagnostics.get("logs", {})
        context_data["workload"] = diagnostics.get("workload", {})
        context_data["diagnostics"] = diagnostics
        context_data["matching_pods"] = [
            pod for pod in pods_data.get("pods", [])
            if _pod_matches_workload(pod, deployment)
        ][:8]

    # Alerts sometimes omit a workload. Use the first unhealthy-looking Pod as
    # an evidence target, never as an automatic mutation target by name guess.
    if not context_data.get("pod") and not (requested_pod or deployment):
        candidate = _select_evidence_pod(pods_data.get("pods", []))
        if candidate and candidate.get("name"):
            span3 = start_span(
                trace,
                "tool.mcp.get_pod_diagnostics.autotarget",
                input={"namespace": namespace, "pod_name": candidate["name"], "tail_lines": 160},
                metadata={"tool": "get_pod_diagnostics", "target_source": "unhealthy_candidate"},
            )
            diagnostics = await mcp_call_tool(
                "get_pod_diagnostics",
                {"namespace": namespace, "pod_name": candidate["name"], "tail_lines": 160},
            )
            end_observation(span3, output=diagnostics, metadata={"events_count": len(diagnostics.get("events", []))})
            context_data.update({
                "pod": diagnostics.get("pod") or candidate,
                "events": {"events": diagnostics.get("events", [])},
                "logs": diagnostics.get("logs", {}),
                "workload": diagnostics.get("workload", {}),
                "diagnostics": diagnostics,
            })
    elif not context_data.get("pod"):
        context_data["target_binding_error"] = (
            f"operator-selected pod/{requested_pod} was not found"
            if requested_pod else f"operator-selected workload/{deployment} was not found"
        )

    end_observation(
        node_span,
        output=context_data,
        metadata={
            "pods_count": len(pods_data.get("pods", [])),
            "target_pod": (context_data.get("pod") or {}).get("name"),
            "has_deep_evidence": bool(context_data.get("diagnostics")),
        },
    )
    update_trace(trace, metadata={"last_stage": "collect_context", "target_pod": (context_data.get("pod") or {}).get("name")})

    return {**state, "k8s_context": context_data, "observability": observability}


async def diagnose(state: SREState) -> SREState:
    """Uses a local LLM for intelligent diagnosis, replacing the previously hardcoded rule matching"""
    alert = state["alert"]
    context = state["k8s_context"]
    trace, observability = _ensure_trace(state, "diagnose")
    model_profile_id = state.get("model_profile_id") or alert.get("model_profile_id") or ""
    target_pod = context.get("pod") or {}
    scoped_pods = [target_pod] if target_pod and (alert.get("deployment") or alert.get("workload_name") or alert.get("pod")) else context.get("pods", {}).get("pods", [])[:5]
    configured_diagnosis_tokens = int(os.getenv("LLM_DIAGNOSIS_MAX_TOKENS", "1400"))
    # DeepSeek reasoning-compatible endpoints can consume a substantial part
    # of the completion budget before emitting the final JSON. A truncated,
    # empty final answer must not silently turn every diagnosis into fallback.
    diagnosis_model_hint = os.getenv("LLM_MODEL", "").lower()
    diagnosis_max_tokens = (
        max(4096, configured_diagnosis_tokens)
        if "deepseek" in diagnosis_model_hint
        else configured_diagnosis_tokens
    )
    llm = get_llm(
        temperature=0.1,
        max_tokens=diagnosis_max_tokens,
        profile_id=model_profile_id or None,
        profile_override=state.get("model_profile_override") or None,
    )

    generation = start_generation(
        trace,
        "02.llm_diagnosis",
        model=getattr(llm, "model_name", os.getenv("LLM_MODEL", "qwen2.5:7b")),
        input={
            "alert": _redact_sensitive(alert),
            "context": {
                "pods": _redact_sensitive(scoped_pods),
                "events": _redact_sensitive(context.get("events", {}).get("events", [])[:10]),
            },
        },
        metadata={
            "model_profile_id": getattr(llm, "profile_id", model_profile_id),
            "cluster": alert.get("cluster") or alert.get("cluster_id"),
            "namespace": alert.get("namespace"),
            "workload": alert.get("deployment") or alert.get("workload_name"),
            "pods_count": len(context.get("pods", {}).get("pods", [])),
            "events_count": len(context.get("events", {}).get("events", [])),
        },
        prompt_name="opsforge.sre.diagnosis.v2",
    )

    safe_alert = _redact_sensitive(alert)
    safe_pods = _redact_sensitive(scoped_pods)
    safe_events = _redact_sensitive(context.get("events", {}).get("events", [])[:20])
    log_triage = triage_kubernetes_logs(context.get("logs", {}))
    safe_diagnostics = _redact_sensitive({
        # Keep the compact high-severity evidence before raw logs so it is not
        # lost when a long model prompt is clipped.
        "log_triage": log_triage,
        "target_pod": context.get("pod", {}),
        "logs": context.get("logs", {}),
        "workload": context.get("workload", {}),
        "services": (context.get("diagnostics") or {}).get("services", []),
        "storage": (context.get("diagnostics") or {}).get("storage", []),
        "node": (context.get("diagnostics") or {}).get("node", {}),
    })
    operator_skills = _redact_sensitive(state.get("operator_skills") or [])
    prompt = f"""You are a senior AIOps / SRE diagnosis expert. Analyze the following Kubernetes alert and cluster context, and give an actionable, concise, production diagnosis conclusion that a junior operator can follow to completion. 

## Alert Information
{safe_alert}

## Cluster Context
Pods: {json.dumps(safe_pods, ensure_ascii=False)}
Events: {json.dumps(safe_events, ensure_ascii=False)}
Deep evidence: {json.dumps(safe_diagnostics, ensure_ascii=False)[:14000]}

## On-Demand Ops Skills
The following content comes from the matched standard Agent Skill. Use it as an expert Runbook , but do not bypass real evidence, the action allowlist, RBAC or human approval: 
{json.dumps(operator_skills, ensure_ascii=False)[:12000]}

## Task
Return the diagnosis result in JSON format, with the following fields: 
- root_cause: root cause analysis (Chinese)
- root_cause_candidates: array of candidate root causes, each containing id, hypothesis, confidence, supporting_evidence, contradicting_evidence, required_next_evidence. At least 2 candidates that can explain the current symptoms must be considered, unless the Kubernetes state already indicates one definite cause
- skill_routing: containing primary_skill_id, secondary_skill_ids, skill_dependencies, strategy_id, strategy_confidence, rationale. Only ids already present in 'On-Demand Ops Skills' may be referenced; choose the primary id; typically only one Skill. Provide secondary_skill_ids only when the root cause spans two different domains and the latter depends on the former's result. In that case list secondary_skill_ids, and give {{from_skill_id,to_skill_id,reason,gate_evidence}}; when a dependency reason or gate evidence is missing, secondary_skill_ids must be empty. strategy_id must be a concrete recovery strategy derived from evidence, rather than the Skill name
- impact: impact scope
- confidence: confidence (0-1)
- risk_level: risk level (low/medium/high/critical)
- blast_radius: impact surface (namespace/service/workload/user-facing dimensions)
- signals: array of key evidence items, each containing source and finding
- immediate_actions: array of expert step objects specific to this incident, each containing title, description, probe, expected_evidence, decision_rule, on_match, on_miss. probe can only be chosen from current_logs/previous_logs/events/workload_spec/pod_metrics/node_conditions/service_endpoints/dns/network_policy/dependency_topology/storage_chain/csi_status/pod_security_context/image_pull_secrets/registry_connectivity/scheduler_constraints/quota/pvc_binding/hpa/recent_changes/pdb_state/certificate_chain/webhook_status/config_ref_exists/cluster_inventory/control_plane_health/workload_inventory/gpu_health/node_system_metrics/node_system_logs/collector_status/telemetry_pipeline/data_freshness/query_schema/sample_records/query_error/query_validation/entity_inventory/topology_model/ebpf_flows/trace_relationships 
- prevention: array of follow-up prevention recommendations
- suggested_action: the recommended action, restricted to execute_plan/investigate; do not use observe as the ops conclusion
- proposed_changes: array of candidate actions, each containing type, target field, reason, rollback and required parameters. type can be chosen from create_workload/patch_workload/restart/scale_out/recreate_pod/patch_hpa/expand_pvc/create_pvc/create_pv/patch_workload_volume/patch_workload_runtime_security/cordon_node/evict_pod/uncordon_node/rollback_workload/patch_service/patch_service_account/create_configmap/patch_pdb/apply_manifest/patch_resource/delete_resource/run_shell/exec_pod/exec_node . Declarative actions must provide a manifest manifest or api_version/kind/name/namespace/patch; Shell actions must provide command, timeout_seconds, Pod/node actions must also provide pod_name/container_name or node_name. Every action must have direct evidence and wait for human approval, must not guess targets, paths, Secret values or configuration content. 
- need_human_approval: whether human approval is required (true/false)

Decision principles: 
1. Do not treat CrashLoop as the default equivalent of restart. Based on evidence, prefer OOM resource remediation, probe remediation, configuration/storage permission remediation, image credential remediation, or scheduling remediation. 
2. ImagePullBackOff when no explicit default imagePullSecret exists, do not recommend a restart; output steps to check the tag, registry, secret, and node networking. 
3. Only when the matched Skill explicitly allows run_shell/exec_pod/exec_node may commands be generated; the command must fully present the target, risk, rollback, and timeout, and enter step-by-step human approval. Prefer the Kubernetes API/YAML, Do not treat kubectl strings as declarative actions. 
4. If the user question Kubernetes/SRE is unrelated to, root_cause write'not an ops issue', suggested_action=investigate, immediate_actions give the key points of a normal answer, and do not generate changes. 
5. immediate_actions must be generated dynamically from real evidence about the current objects, not copied from a fixed playbook. Each step must clearly state'what to check, why to check it, which result supports/excludes which root cause, and how to proceed next'; scope confirmation, parallel evidence collection, at least two root-cause branches, change gates, minimal change, SLI/SLO recovery verification and alternative strategies after failure, usually 6-10 items. 
6. Symptoms must be distinguished from root causes. Without previous logs, Events or real configuration evidence, do not treat restart as the default fix. 
7. For complex problems, cover rollout regression, PDB deadlock, Service selector/Endpoint, Quota/LimitRange, DNS/CNI, CSI/PVC, certificate/Webhook, node pressure, and dependency failures. 
8. When an ops Skill applies, follow its evidence order and recovery criteria; Skill when the Skill conflicts with live evidence, live evidence prevails. 
9. If logs do not exist, Pod has been deleted, or the container has not produced logs yet, first use Events/status/Workload templates to check for PVC, image, ConfigMap, quota, or scheduling blockers; without template-level blockers, propose recreate_pod as a diagnostic recreation, and after the recreation, re-collect current/previous logs. 
10. Do not rely on literal keyword matching alone. First reduce the application//framework-wrapped errors back to the underlying resource operations, then cross-validate against Pod YAML . For example `unable/can't open database file` may be a missing parent directory, volumeMount/subPath error, a read-only root filesystem, Container UID/GID without write permission, a full disk or a corrupted database file; only when at least one class of corroborating evidence from log paths, volumeMount, securityContext, PVC/PV/Events supports it, raise the'write path permission'confidence and match the volume permission Skill. lock/WAL/PID/temp file creation failures use the same reasoning. 
11. List supporting evidence and counter-evidence for every candidate root cause. Do not force a match based on a Skill name, user description, or a single similar word; output candidate root causes first, then pick the primary Skill. A stage validation failure of the primary Skill does not mean the whole Skill failed, and chained Skill should advance to the next stage based on new evidence gathered after the failure. 
12. If the logs explicitly state that a configuration path `is not writable`, database/lock/WAL fails to start on that path, and Pod YAML proves the path is on a volumeMount, securityContext is not root, `root_workload_security_context` must be `root_workload_security_context` listed as a candidate strategy; if its evidence strength is the highest, it may serve as strategy_id. It remains a high-risk proposal, the server must re-check the live YAML and obtain human approval, , it cannot be executed directly. If there is no space, I/O, database corruption, or NFS root_squash evidence, , downgrade that strategy and list the counter-evidence. 
13. Order strictly by evidence cost: first read from log_triage.priority the ERROR/FATAL/PANIC and WARNING, then read the previous/current raw log tails; when the root cause still cannot be closed, expand to Pod status, Workload YAML, Events, the storage chain and dependency topology. If high-priority logs have already closed a local root cause against the live YAML , do not treat dependency_topology/CMDB as a recovery precondition. 
14. For new write-path permission incidents, prefer keeping the application container not as root and align UID/GID/fsGroup; but if the live Workload already fully uses a matching non root securityContext, and the current new logs still explicitly report the same mount path as unwritable, that configuration is itself evidence of'the non root stage has already failed', , regenerating the exact same ineffective patch is forbidden, a complete root fallback requiring separate human approval may be proposed. After each stage, verify that the new Pod Ready, error logs are gone, and the restart count is stable, if not recovered, continue to the next stage of the same Skill . 
15. `skill-crashloop-root-cause` is only a non-terminal triage router, owns no write actions, and cannot serve as the final selected_skill_id. It must actively collect the missing evidence, and hand over to the concrete permission, PVC/PV, OOM, probe, configuration, image, or dependency Skill; ordinary probe failures should be recorded and the other evidence channels continued. 

Return only JSON, with no other content. """

    try:
        configured_timeout = os.getenv("SRE_DIAGNOSIS_TIMEOUT_SECONDS", "").strip()
        # The graph timeout must be longer than the model client's read
        # timeout. Otherwise the outer asyncio guard can cancel a valid
        # DeepSeek response while the HTTP client is still waiting, which
        # makes the UI look stuck between evidence collection and diagnosis.
        default_timeout = max(
            75.0,
            float(os.getenv("LLM_READ_TIMEOUT_SECONDS", "45")) + 15.0,
        )
        diagnosis_timeout = max(
            0.05,
            min(
                float(configured_timeout) if configured_timeout else default_timeout,
                180.0,
            ),
        )
        response = await asyncio.wait_for(
            asyncio.to_thread(
                llm.invoke,
                prompt,
                response_format={"type": "json_object"},
            ),
            timeout=diagnosis_timeout,
        )
        if not str(getattr(response, "content", "") or "").strip():
            metadata = getattr(response, "response_metadata", {}) or {}
            reasoning = (getattr(response, "additional_kwargs", {}) or {}).get(
                "reasoning_content"
            )
            raise RuntimeError(
                "LLM returned no final diagnosis JSON"
                f" (finish_reason={metadata.get('finish_reason') or 'unknown'},"
                f" reasoning_content={bool(reasoning)}, max_tokens={diagnosis_max_tokens})"
            )
        diagnosis = _extract_json_object(response.content)

        # 安全获取 token 用量
        try:
            um = getattr(response, "usage_metadata", {}) or {}
            tm = getattr(response, "response_metadata", {}).get("token_usage", {})
            in_tok = int(um.get("input_tokens", tm.get("input_tokens", 0)))
            out_tok = int(um.get("output_tokens", tm.get("output_tokens", 0)))
        except Exception:
            in_tok = out_tok = 0

        cost_usd = estimate_llm_cost_usd(
            {"input_tokens": in_tok, "output_tokens": out_tok, "total_tokens": in_tok + out_tok},
            model_profile_id=getattr(llm, "profile_id", model_profile_id) or model_profile_id,
            model=getattr(llm, "model_name", os.getenv("LLM_MODEL", "qwen2.5:7b")),
        )
        end_observation(
            generation,
            output=_redact_sensitive(diagnosis),
            usage={"input_tokens": in_tok, "output_tokens": out_tok},
            metadata={"estimated_cost_usd": cost_usd},
        )
        quality_scores = quality_score_from_diagnosis(diagnosis, context)
        for score_name, score_value in quality_scores.items():
            score_observation(
                trace,
                name=f"sre_diagnosis.{score_name}",
                value=score_value,
                comment=f"OpsForge diagnostic quality score: {score_name}",
                metadata={"stage": "diagnose", "model_profile_id": getattr(llm, "profile_id", model_profile_id)},
            )
        diagnosis["diagnosis_metadata"] = {
            "source": "llm",
            "model": getattr(llm, "model_name", os.getenv("LLM_MODEL", "qwen2.5:7b")),
            "model_profile_id": getattr(llm, "profile_id", model_profile_id),
            "token_usage": {
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "total_tokens": in_tok + out_tok,
            },
            "estimated_cost_usd": cost_usd,
            "quality_scores": quality_scores,
            "langfuse_trace_id": observability.get("trace_id"),
            "langfuse_session_id": observability.get("session_id"),
        }

    except Exception as e:
        diagnosis = _fallback_diagnosis(alert, context)
        diagnosis["llm_error"] = {
            "type": type(e).__name__,
            "message": str(e),
            "trace": traceback.format_exc(limit=4),
        }

        end_observation(
            generation,
            output=_redact_sensitive(diagnosis),
            status_message=f"fallback: LLM failed, using rule-based diagnosis: {e}",
            level="ERROR",
        )
        quality_scores = quality_score_from_diagnosis(diagnosis, context)
        for score_name, score_value in quality_scores.items():
            score_observation(trace, name=f"sre_diagnosis.{score_name}", value=score_value, comment="fallback diagnosis score")
        diagnosis["diagnosis_metadata"] = {
            "source": "fallback",
            "model": getattr(llm, "model_name", os.getenv("LLM_MODEL", "qwen2.5:7b")),
            "model_profile_id": getattr(llm, "profile_id", model_profile_id),
            "token_usage": {},
            "quality_scores": quality_scores,
            "langfuse_trace_id": observability.get("trace_id"),
            "langfuse_session_id": observability.get("session_id"),
        }

    diagnosis["evidence"] = {
        "pods": context.get("pods", {}).get("pods", [])[:5],
        "events": context.get("events", {}).get("events", [])[:10],
    }
    diagnosis.setdefault("risk_level", "medium")
    diagnosis.setdefault("blast_radius", diagnosis.get("impact", "Pending evaluation"))
    diagnosis.setdefault("signals", [])
    diagnosis.setdefault("immediate_actions", [])
    diagnosis.setdefault("prevention", [])
    diagnosis.setdefault("proposed_changes", [])

    remediation_plan = build_remediation_plan(alert, diagnosis, context)
    top_hypothesis = (remediation_plan.get("hypotheses") or [{}])[0]
    root_text = str(diagnosis.get("root_cause") or "").lower()
    if top_hypothesis and any(term in root_text for term in ("Unknown", "unknown", "Insufficient evidence", "Human intervention")):
        confidence = float(top_hypothesis.get("confidence") or 0.0)
        if confidence >= 0.62:
            matched = top_hypothesis.get("matched_evidence") or []
            evidence_sources = ", ".join(sorted({str(item.get("source") or "") for item in matched if item.get("source")})[:4])
            diagnosis["root_cause"] = (
                f"{top_hypothesis.get('title') or top_hypothesis.get('id')}. "
                f"Evidence sources: {evidence_sources or 'runtime evidence'}; "
                f"confidence {confidence:.2f}. "
            )
    engine_changes = remediation_plan.get("changes") or []
    llm_changes = []
    for raw_change in diagnosis.get("proposed_changes") or []:
        if not isinstance(raw_change, dict):
            continue
        candidate = dict(raw_change)
        candidate.setdefault("type", "patch_workload" if candidate.get("patch") else "")
        if candidate.get("type") in ACTION_CATALOG:
            llm_changes.append(candidate)
    diagnosis["proposed_changes"] = llm_changes
    if llm_changes and diagnosis.get("diagnosis_metadata", {}).get("source") == "llm":
        # 模型基于本轮真实证据给出的结构化方案是主计划; 确定性引擎只负责
        # 动作目录, 风险和审批门禁, 不能再用固定 runbook 覆盖模型方案. 
        adopted = []
        for candidate in llm_changes:
            action = str(candidate.get("type") or "")
            policy = ACTION_CATALOG[action]
            adopted.append({
                **candidate,
                "risk": "high" if action in {"apply_manifest", "patch_resource", "delete_resource", "run_shell", "exec_pod", "exec_node"} else candidate.get("risk") or policy["risk"],
                "auto_allowed": False,
                "rollback": candidate.get("rollback") or policy["rollback"],
                "selection_source": "llm_evidence_plan",
            })
        remediation_plan["changes"] = adopted
        remediation_plan["decision"] = "ready_for_approval"
        remediation_plan["reason"] = "AI has generated a structured plan based on live evidence; waiting for dynamic Skill validation and human approval. "
        remediation_plan["change_source"] = "llm"
    elif not llm_changes and engine_changes:
        diagnosis["proposed_changes"] = engine_changes
    expert_steps = expert_steps_from_diagnosis(diagnosis)
    if diagnosis.get("diagnosis_metadata", {}).get("source") == "llm" and len(expert_steps) >= 4:
        remediation_plan["steps"] = expert_steps
        remediation_plan["planning_engine"] = "LLMEvidenceExpertPlanner/v1 + EvidenceRunbookEngine guardrails"
        remediation_plan["step_source"] = "llm_evidence_expert"
    else:
        remediation_plan["planning_engine"] = "EvidenceRunbookEngine/v1 fallback"
        remediation_plan["step_source"] = "deterministic_fallback"
    diagnosis["remediation_plan"] = remediation_plan
    diagnosis["root_cause_hypotheses"] = remediation_plan.get("hypotheses", [])
    diagnosis["immediate_actions"] = remediation_plan.get("steps") or diagnosis.get("immediate_actions", [])

    metadata = diagnosis.setdefault("diagnosis_metadata", {})
    if isinstance(metadata, dict):
        metadata.setdefault("quality_scores", quality_score_from_diagnosis(diagnosis, context))
        metadata.setdefault("langfuse_trace_id", observability.get("trace_id"))
        metadata.setdefault("langfuse_session_id", observability.get("session_id"))
    observability["quality_scores"] = metadata.get("quality_scores", {})
    observability["model_profile_id"] = metadata.get("model_profile_id")
    observability["estimated_cost_usd"] = metadata.get("estimated_cost_usd", 0)
    update_trace(trace, output=diagnosis, metadata={"last_stage": "diagnose", "quality_scores": observability.get("quality_scores")})

    return {**state, "diagnosis": diagnosis, "observability": observability}


def _fallback_diagnosis(alert: dict, context: dict) -> dict:
    """Rule-matching fallback — the safety-net logic when the LLM is unavailable"""
    alert_name = alert.get("alert_name", "")
    pods = context.get("pods", {}).get("pods", [])
    evidence_text = json.dumps(_redact_sensitive({
        "pod": context.get("pod", {}),
        "events": context.get("events", {}),
        "logs": context.get("logs", {}),
        "diagnostics": context.get("diagnostics", {}),
    }), ensure_ascii=False).lower()

    crash_states = ["CrashLoopBackOff", "Error", "ImagePullBackOff"]
    has_crash = any(
        any(s.lower() in " ".join([
            str(c.get("state", "")),
            str(c.get("reason", "")),
            str((c.get("state_detail") or {}).get("reason", "")),
            str((c.get("state_detail") or {}).get("message", "")),
        ]).lower() for s in crash_states)
        for p in pods
        for c in p.get("containers", [])
    ) or any(term in evidence_text for term in ("crashloopbackoff", "back-off restarting", "imagepullbackoff", "errimagepull"))

    explicit_write_failure = any(term in evidence_text for term in (
        "permission denied",
        "can't create directory",
        "cannot create directory",
        "read-only file system",
        " is not writable",
        "data directory is not writable",
        "attempt to write a readonly database",
        "attempt to write a read-only database",
    ))
    wrapped_write_failure = any(term in evidence_text for term in (
        "unable to open database file",
        "can't open database file",
        "cannot open database file",
        "failed to create lock file",
        "failed to open pid file",
        "failed to create wal",
    ))
    has_volume_evidence = any(term in evidence_text for term in (
        "volume_mount", "volumemount", "mount_path", "mountpath", "persistentvolumeclaim",
    ))
    has_nonroot_evidence = any(term in evidence_text for term in (
        '"runasnonroot": true', '"run_as_non_root": true',
        '"runasuser": 472', '"run_as_user": 472',
        '"runasuser": 1000', '"run_as_user": 1000',
    ))
    if explicit_write_failure or (wrapped_write_failure and has_volume_evidence and has_nonroot_evidence):
        return {
            "root_cause": "The logs show an unwritable directory or a database/lock file open failure, which corroborates the mount and the non-root securityContext; suspect a mismatch between the volume owner/group and the runtime UID/GID first. ",
            "impact": "The target Pod cannot complete startup or application initialization; available Workload replicas may be insufficient. ",
            "confidence": 0.86,
            "risk_level": "high",
            "blast_radius": "The target Workload and upstream callers depending on its service will be affected. ",
            "signals": [{"source": "logs+workload_spec", "finding": "Directory/database write failure, cross-validated against volumeMount and the non-root securityContext"}],
            "immediate_actions": [
                {"title": "Read the previous logs", "description": "Confirm whether the failure happened in the startup initialization phase or the application runtime phase. ", "probe": "previous_logs"},
                {"title": "Verify the runtime user and mount points", "description": "Check runAsUser/runAsGroup, volumeMount, and PVC/PV. ", "probe": "pod_security_context"},
                {"title": "Dynamically match a permission recovery Skill", "description": "Compare the failing path, runtime user, initContainer, mounts, and storage backend, then generate the actual YAML or an approval-gated command; do not presuppose a fixed fix. ", "probe": "storage_chain"},
            ],
            "prevention": ["Verify the image runtime user and storage directory permissions before release", "Distill a storage permission Skill for core stateful services"],
            "suggested_action": "execute_plan",
            "need_human_approval": True,
        }

    if has_crash or alert_name == "KubePodCrashLooping":
        return {
            "root_cause": "Container crashes repeatedly; possible causes: OOM, startup failure, configuration error",
            "impact": "Service unavailable or partially available",
            "confidence": 0.85,
            "risk_level": "high",
            "blast_radius": "Some or all replicas of the target Deployment may be unavailable; without redundancy, user requests are affected",
            "signals": [{"source": "pod_status", "finding": "CrashLoopBackOff/Error/ImagePullBackOff or a corresponding alert detected"}],
            "immediate_actions": [
                "Collect evidence: review Pod Events, current/previous logs, exit codes, and recent changes",
                "Branch logic: OOM goes to resource remediation, probe failure goes to startupProbe/readiness remediation, mount/permission failure is resolved on the configuration or storage side based on live evidence and the dynamic Skill, and image failure goes to registry/secret remediation",
                "Change gate: confirm the impact scope, replica redundancy, rollback path, and human approval",
                "Execution verification: after the change, observe new Pod Ready, restart_count, Events, and application liveness",
            ],
            "prevention": ["Add startup probe and resource limit alerts", "Configure multiple replicas and a PDB for core services", "Distill a CrashLoop runbook"],
            "suggested_action": "investigate",
            "need_human_approval": True,
        }

    if alert_name == "HighCPUUsage":
        return {
            "root_cause": "Deployment CPU usage persistently exceeds the threshold",
            "impact": "Latency rising; request processing is slowing down",
            "confidence": 0.82,
            "risk_level": "medium",
            "blast_radius": "Throughput of the target service is dropping and may propagate to the upstream call chain",
            "signals": [{"source": "alert", "finding": "CPU usage persistently exceeds the threshold"}],
            "immediate_actions": ["Check the HPA status", "Check whether abnormal traffic exists", "Temporarily scale out replicas"],
            "prevention": ["Refine the HPA policy", "Establish a capacity baseline", "Configure rate limiting and degradation for traffic bursts"],
            "suggested_action": "scale_out",
            "need_human_approval": True,
        }

    if alert_name == "KubePodPending":
        return {
            "root_cause": "Pod cannot be scheduled, possibly due to insufficient resources or node affinity mismatch",
            "impact": "New replicas cannot start",
            "confidence": 0.88,
            "risk_level": "medium",
            "blast_radius": "The release or scale-out flow is blocked; with insufficient existing replicas, service capacity is affected",
            "signals": [{"source": "scheduler", "finding": "The Pod has been Pending for a long time"}],
            "immediate_actions": ["Review scheduling events", "Check node resources and taints/tolerations", "Check the PVC or image pull status"],
            "prevention": ["Add resource utilization alerts", "Improve node pool capacity policy", "Validate resource quotas before release"],
            "suggested_action": "investigate",
            "need_human_approval": False,
        }

    return {
        "root_cause": "Unknown exception; human intervention required",
        "impact": "Pending evaluation",
        "confidence": 0.3,
        "risk_level": "medium",
        "blast_radius": "Unknown; continue investigating with the surrounding context",
        "signals": [],
        "immediate_actions": ["Review Pod Events", "Review application logs", "Confirm recent changes"],
        "prevention": ["Complete the alert labels", "Add service topology and the runbook"],
        "suggested_action": "investigate",
        "need_human_approval": True,
    }


async def decide_action(state: SREState) -> SREState:
    diagnosis = state["diagnosis"]
    alert = state["alert"]
    trace, observability = _ensure_trace(state, "decide_action")
    span = start_span(
        trace,
        "03.decision_gate",
        input={
            "risk_level": diagnosis.get("risk_level"),
            "confidence": diagnosis.get("confidence"),
            "proposed_changes": diagnosis.get("proposed_changes", []),
        },
        metadata={"node": "decide_action", "gate": "human_approval_and_action_catalog"},
    )

    remediation_plan = diagnosis.get("remediation_plan") or {}
    proposed_changes = diagnosis.get("proposed_changes") or remediation_plan.get("changes") or []
    target = remediation_plan.get("target") or {}
    workload_name = alert.get("deployment") or alert.get("workload_name") or target.get("workload_name") or ""
    action = "execute_plan" if proposed_changes else "investigate"
    decision_source = "evidence_runbook_engine"
    need_approval = diagnosis.get("need_human_approval", True)

    requested_auto_healing = bool(alert.get("auto_healing_enabled", False))
    decision = {
        "action": action,
        # SRE Graph is a diagnosis/planning surface only. Real mutations are
        # exclusively executed by the OpsJob state machine with per-step approval.
        "require_human_approval": True if proposed_changes else bool(need_approval),
        "dry_run": True,
        "auto_healing_enabled": False,
        "requested_auto_healing": requested_auto_healing,
        "source": decision_source,
        "reason": diagnosis["root_cause"],
        "proposed_changes": proposed_changes,
        "diagnostic_actions": remediation_plan.get("diagnostic_actions", []),
        "runbook_id": remediation_plan.get("runbook_id", "unknown"),
        "success_criteria": remediation_plan.get("success_criteria", []),
        "target": {
            "namespace": alert.get("namespace", "default"),
            "workload_type": alert.get("workload_type") or target.get("workload_type") or "Deployment",
            "workload_name": workload_name or "unknown",
            "pod_name": target.get("pod_name") or alert.get("pod") or "",
        },
    }

    score_observation(
        trace,
        name="sre_decision.has_executable_plan",
        value=1.0 if proposed_changes else 0.0,
        comment=decision.get("reason", ""),
        metadata={"runbook_id": decision.get("runbook_id"), "dry_run": decision.get("dry_run")},
    )
    score_observation(
        trace,
        name="sre_decision.requires_human_approval",
        value=1.0 if decision.get("require_human_approval") else 0.0,
        metadata={"auto_healing_requested": requested_auto_healing, "forced_dry_run": True},
    )
    end_observation(span, output=decision)
    update_trace(trace, metadata={"last_stage": "decide_action", "runbook_id": decision.get("runbook_id")})

    return {**state, "decision": decision, "observability": observability}


async def call_healing_agent(state: SREState) -> SREState:
    decision = state["decision"]
    trace, observability = _ensure_trace(state, "healing")
    span = start_span(
        trace,
        "04.healing_agent",
        input={"decision": decision},
        metadata={"node": "call_healing_agent", "action": decision.get("action")},
    )

    if decision["action"] == "investigate":
        remediation = {
            "executed": False,
            "message": "An executable deep diagnosis plan has been generated; after evidence collection is complete, root causes will be re-scored and controlled changes generated. ",
            "reason": decision.get("reason"),
            "decision_source": decision.get("source"),
            "diagnostic_actions": decision.get("diagnostic_actions", []),
        }
        end_observation(span, output=remediation, metadata={"executed": False, "reason": "investigate_only"})
        return {
            **state,
            "remediation": remediation,
            "observability": observability,
        }

    # Do not call the Healing Agent from a chat/alert graph. That path used to
    # let auto_healing_enabled turn an LLM decision into a write before the
    # canonical Skill gate and operator approval. The UI/API now submits the
    # returned plan to OpsJob, which owns approval, execution and verification.
    if decision.get("proposed_changes"):
        remediation = {
            "executed": False,
            "status": "awaiting_ops_job_approval",
            "message": "A controlled remediation plan has been generated; real changes must be submitted as a unified ops task and approved item by item by a human. ",
            "reason": decision.get("reason"),
            "changes": decision.get("proposed_changes") or [],
            "target": decision.get("target") or {},
        }
        end_observation(span, output=remediation, metadata={"executed": False, "reason": "ops_job_approval_required"})
        return {**state, "remediation": remediation, "observability": observability}

    payload = {
        "id": str(uuid.uuid4()),
        "source_agent": "agentic-sre",
        "target_agent": "healing-agent",
        "task_type": "healing.execute",
        "priority": "high",
        "payload": {
            "namespace": decision["target"]["namespace"],
            "workload_type": decision["target"]["workload_type"],
            "workload_name": decision["target"]["workload_name"],
            "action": decision["action"],
            "reason": decision["reason"],
            "dry_run": decision["dry_run"],
            "patch": (decision.get("proposed_changes") or [{}])[0].get("patch") if decision.get("proposed_changes") else None,
            "changes": decision.get("proposed_changes") or [],
        },
    }

    try:
        async with _http_client() as client:
            resp = await client.post(HEALING_AGENT_URL, json=payload)
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        error_payload = {
            "executed": False,
            "status": "failed",
            "error": f"healing-agent request failed: {type(e).__name__}: {e}",
        }
        end_observation(span, output=error_payload, status_message=error_payload["error"], level="ERROR")
        return {
            **state,
            "remediation": error_payload,
            "observability": observability,
        }

    remediation = data.get("result", data)
    end_observation(span, output=remediation, metadata={"executed": bool((remediation or {}).get("executed")) if isinstance(remediation, dict) else None})
    score_observation(
        trace,
        name="sre_healing.executed",
        value=1.0 if isinstance(remediation, dict) and remediation.get("executed") else 0.0,
        metadata={"action": decision.get("action"), "dry_run": decision.get("dry_run")},
    )
    update_trace(trace, metadata={"last_stage": "healing", "healing_status": (remediation or {}).get("status") if isinstance(remediation, dict) else ""})
    return {**state, "remediation": remediation, "observability": observability}


async def call_incident_agent(state: SREState) -> SREState:
    alert = state["alert"]
    diagnosis = state["diagnosis"]
    trace, observability = _ensure_trace(state, "incident")

    payload = {
        "id": str(uuid.uuid4()),
        "source_agent": "agentic-sre",
        "target_agent": "incident-agent",
        "task_type": "incident.create_or_update",
        "priority": alert.get("priority", "high"),
        "payload": {
            "title": f"K8S Alert: {alert.get('alert_name')}",
            "severity": alert.get("severity", "P2"),
            "namespace": alert.get("namespace", "default"),
            "service": alert.get("service", alert.get("deployment")),
            "summary": diagnosis["root_cause"],
            "status": "open",
        },
    }
    span = start_span(
        trace,
        "05.incident_agent",
        input=payload,
        metadata={"node": "call_incident_agent", "severity": payload["payload"].get("severity")},
    )

    try:
        async with _http_client() as client:
            resp = await client.post(INCIDENT_AGENT_URL, json=payload)
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        incident = {
            "incident_id": f"INC-{uuid.uuid4().hex[:8]}",
            "title": payload["payload"]["title"],
            "severity": payload["payload"]["severity"],
            "namespace": payload["payload"]["namespace"],
            "service": payload["payload"]["service"],
            "summary": payload["payload"]["summary"],
            "status": "open",
            "agent_error": f"incident-agent request failed: {type(e).__name__}: {e}",
        }
        end_observation(span, output=incident, status_message=incident["agent_error"], level="ERROR")
        return {**state, "incident": incident, "observability": observability}

    incident = data.get("result", data)
    end_observation(span, output=incident)
    update_trace(trace, metadata={"last_stage": "incident", "incident_id": (incident or {}).get("incident_id") if isinstance(incident, dict) else ""})
    return {**state, "incident": incident, "observability": observability}


async def call_postmortem_agent(state: SREState) -> SREState:
    trace, observability = _ensure_trace(state, "postmortem")
    payload = {
        "id": str(uuid.uuid4()),
        "source_agent": "agentic-sre",
        "target_agent": "postmortem-agent",
        "task_type": "postmortem.generate",
        "priority": "medium",
        "payload": {
            "incident": state.get("incident"),
            "diagnosis": state.get("diagnosis"),
            "remediation": state.get("remediation"),
        },
    }
    span = start_span(
        trace,
        "06.postmortem_agent",
        input=payload,
        metadata={"node": "call_postmortem_agent", "incident_id": (state.get("incident") or {}).get("incident_id")},
    )

    try:
        async with _http_client() as client:
            resp = await client.post(POSTMORTEM_AGENT_URL, json=payload)
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        postmortem = {
            "report": f"# Post-Mortem generation failed\n\n{type(e).__name__}: {e}",
            "agent_error": f"postmortem-agent request failed: {type(e).__name__}: {e}",
        }
        end_observation(span, output=postmortem, status_message=postmortem["agent_error"], level="ERROR")
        return {
            **state,
            "postmortem": postmortem,
            "observability": observability,
        }

    postmortem = data.get("result", data)
    end_observation(span, output=postmortem)
    update_trace(trace, metadata={"last_stage": "postmortem"})
    return {**state, "postmortem": postmortem, "observability": observability}


async def summarize(state: SREState) -> SREState:
    alert = state["alert"]
    diagnosis = state["diagnosis"]
    decision = state["decision"]
    remediation = state.get("remediation")
    incident = state.get("incident")
    trace, observability = _ensure_trace(state, "summarize")
    span = start_span(
        trace,
        "07.summarize",
        input={
            "diagnosis": diagnosis,
            "decision": decision,
            "remediation": remediation,
            "incident": incident,
        },
        metadata={"node": "summarize"},
    )

    def _lines(items, limit: int = 5) -> str:
        if not items:
            return "- No clear evidence yet"
        rows = []
        for item in items[:limit]:
            if isinstance(item, dict):
                finding = item.get("finding") or item.get("message") or item.get("reason") or json.dumps(item, ensure_ascii=False)
                source = item.get("source")
                rows.append(f"- {source + ': ' if source else ''}{finding}")
            else:
                rows.append(f"- {item}")
        return "\n".join(rows)

    action = decision.get("action") or diagnosis.get("suggested_action") or "investigate"
    dry_run = decision.get("dry_run")
    approval = decision.get("require_human_approval")
    executed = remediation.get("executed") if isinstance(remediation, dict) else False
    remediation_msg = ""
    if isinstance(remediation, dict):
        remediation_msg = remediation.get("message") or remediation.get("error") or remediation.get("reason") or ""
    incident_id = incident.get("incident_id") if isinstance(incident, dict) else ""

    final_answer = f"""
## Conclusion
{diagnosis.get("root_cause") or "Not enough evidence yet to locate the root cause. "}

## Impact
- Scope: {diagnosis.get("impact") or diagnosis.get("blast_radius") or "Pending confirmation"}
- risk: {diagnosis.get("risk_level") or "medium"}
- confidence: {diagnosis.get("confidence", "n/a")}

## Evidence Trail
{_lines(diagnosis.get("signals") or [])}

## Next Steps
{_lines(diagnosis.get("immediate_actions") or [])}

## Execution Status
- Recommended Action: {action}
- Current Mode: {"Diagnosis/Pending confirmation" if dry_run else "Execution Allowed"}
- Human Approval: {"Required" if approval else "Not Required"}
- Healing Agent: {"Executed" if executed else "Not Executed"}{f"; {remediation_msg}" if remediation_msg else ""}
{f"- Incident ID: {incident_id}" if incident_id else ""}

## Prevention Recommendations
{_lines(diagnosis.get("prevention") or [], 4)}
"""
    observability.update({
        "trace_id": observation_id(trace, observability.get("trace_id", "")),
        "quality_scores": (diagnosis.get("diagnosis_metadata") or {}).get("quality_scores", {}),
        "estimated_cost_usd": (diagnosis.get("diagnosis_metadata") or {}).get("estimated_cost_usd", 0),
        "token_usage": (diagnosis.get("diagnosis_metadata") or {}).get("token_usage", {}),
        "model_profile_id": (diagnosis.get("diagnosis_metadata") or {}).get("model_profile_id", ""),
        "completed": True,
    })
    end_observation(span, output={"final_answer": final_answer, "observability": observability})
    update_trace(
        trace,
        output={"final_answer": final_answer, "diagnosis": diagnosis, "decision": decision, "remediation": remediation},
        metadata={
            "last_stage": "summarize",
            "quality_scores": observability.get("quality_scores", {}),
            "estimated_cost_usd": observability.get("estimated_cost_usd", 0),
        },
    )
    flush_observability()
    _TRACE_CACHE.pop(observability.get("trace_id", ""), None)
    return {**state, "observability": observability, "final_answer": final_answer}


def should_generate_postmortem(state: SREState) -> Literal["postmortem", "end"]:
    severity = state["alert"].get("severity", "P2")
    return "postmortem" if severity in ["P0", "P1", "P2"] else "end"


# ============================================================
# Graph Build
# ============================================================
def build_graph():
    graph = StateGraph(SREState)

    graph.add_node("collect_context", collect_context)
    graph.add_node("diagnose", diagnose)
    graph.add_node("decide_action", decide_action)
    graph.add_node("healing", call_healing_agent)
    graph.add_node("incident", call_incident_agent)
    graph.add_node("postmortem", call_postmortem_agent)
    graph.add_node("summarize", summarize)

    graph.set_entry_point("collect_context")
    graph.add_edge("collect_context", "diagnose")
    graph.add_edge("diagnose", "decide_action")
    graph.add_edge("decide_action", "healing")
    graph.add_edge("healing", "incident")

    graph.add_conditional_edges(
        "incident",
        should_generate_postmortem,
        {"postmortem": "postmortem", "end": "summarize"},
    )

    graph.add_edge("postmortem", "summarize")
    graph.add_edge("summarize", END)

    return graph.compile()


# ============================================================
# Standalone entry point
# ============================================================
async def run_standalone():
    app = build_graph()

    alert = {
        "alert_name": "KubePodCrashLooping",
        "namespace": "default",
        "deployment": "your-workload",
        "service": "your-service",
        "severity": "P1",
        "priority": "critical",
    }

    result = await app.ainvoke({"alert": alert})
    print(result["final_answer"])

    if "postmortem" in result:
        print(result["postmortem"]["report"])


if __name__ == "__main__":
    import asyncio

    asyncio.run(run_standalone())
