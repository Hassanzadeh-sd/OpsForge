import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Clock3, FileText, Loader2, ShieldCheck, Square, TerminalSquare } from "lucide-react";

import { apiGet, apiPost, asList } from "../lib/api";


export type OpsPlan = {
  id?: string;
  title?: string;
  target?: string;
  summary?: string;
  steps?: any[];
  changes?: any[];
  success_criteria?: any[];
  [key: string]: any;
};


function classNames(...items: Array<string | false | undefined>) {
  return items.filter(Boolean).join(" ");
}

const ACTIVE_STATUSES = new Set(["queued", "running", "awaiting_approval", "resume_pending", "cancelling"]);
const TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled", "unresolved", "blocked"]);
const ACTIVE_EVENT_STAGES = new Set([
  "queued", "starting", "attempt", "collecting_priority_logs", "collecting_evidence", "step_start", "step_waiting",
  "diagnosing", "diagnosis_waiting", "root_cause_diagnosing", "llm_planning", "skill_router_processing",
  "deterministic_replan_start", "deterministic_replan", "skill_routed", "evidence_plan_ready",
  "skill_evidence_refreshed", "skill_chain_ready", "execution_preflight", "change_start", "change_waiting",
  "change_approval_received", "verifying", "replanning", "summarizing", "strategy_switch",
  "continuation_wait", "resume_pending",
]);
const EXECUTION_PHASES = ["Collect evidence", "Root cause diagnosis", "Submit change", "Recovery Verification"];
const HIGH_RISK_ACTIONS = new Set([
  "apply_manifest", "patch_resource", "delete_resource", "run_shell", "exec_pod", "exec_node",
  "create_workload", "expand_pvc", "create_pvc", "create_pv", "patch_workload_volume",
  "patch_workload_runtime_security",
  "cordon_node", "evict_pod", "uncordon_node", "rollback_workload", "patch_service",
  "create_configmap", "patch_pdb",
]);

function formatTime(value: unknown) {
  if (!value) return "-";
  const date = new Date(String(value));
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function stageLabel(stage: unknown) {
  const key = String(stage || "");
  const labels: Record<string, string> = {
    apply_manifest: "Apply Kubernetes YAML", patch_resource: "Modify Kubernetes Resources", delete_resource: "Delete Kubernetes Resources",
    run_shell: "Run platform Shell", exec_pod: "Execute Pod Command", exec_node: "Run node command",
    queued: "Queued",
    starting: "Starting",
    attempt: "Strategy attempt",
    release_gate: "Risk gate",
    release_blocked: "Gate blocked",
    collecting_priority_logs: "Priority read Pod Log",
    pod_logs_collected: "Pod logs read",
    pod_logs_unavailable: "Pod log read failed",
    collecting_evidence: "Collect evidence",
    collecting_evidence_done: "Evidence complete",
    log_triage_done: "Log triage complete",
    diagnosing: "Root cause diagnosis",
    diagnosis_waiting: "Root cause diagnosis in progress",
    root_cause_diagnosing: "Root cause diagnosis in progress",
    llm_planning: "LLM Root cause planning",
    llm_planning_done: "LLM diagnosis returned",
    llm_planning_failed: "LLM diagnosis degraded",
    skill_router_processing: "Skill Router In progress",
    skill_router_done: "Skill Router Completed",
    skill_router_timeout: "Skill Router Tripped",
    skill_router_failed: "Skill Router Abnormal termination",
    deterministic_replan_start: "Deterministic root cause planning",
    deterministic_replan: "Deterministic root cause planning",
    deterministic_replan_done: "Deterministic root cause planning complete",
    deterministic_replan_timeout: "Deterministic root cause planning tripped",
    deterministic_replan_failed: "Deterministic root cause planning abnormally terminated",
    root_cause_diagnosed: "Root cause diagnosis complete",
    diagnosis_done: "Root cause diagnosis complete",
    skill_routed: "Skill Dynamic routing",
    evidence_plan_ready: "Progressive evidence plan",
    skill_evidence_refreshed: "Skill evidence re-collected",
    skill_chain_ready: "Skill execution chain",
    step_waiting: "Diagnosis in progress",
    step_start: "Diagnosis started",
    step_done: "Diagnosis complete",
    execution_preflight: "Execution permission precheck",
    execution_preflight_done: "Execution permission confirmed",
    execution_permission_blocked: "Execution permission blocked",
    change_waiting: "Waiting for change receipt",
    change_start: "Submit change",
    change_done: "Change receipt",
    awaiting_change_approval: "Waiting for step-by-step confirmation",
    change_approval_received: "Confirmation received",
    change_approved: "Step approved",
    stage_timeout: "Stage timeout",
    verifying: "Recovery Verification",
    verification_done: "Verification complete",
    replanning: "Root cause re-diagnosis after failure",
    summarizing: "Generate conclusion",
    strategy_switch: "Switch strategy",
    continuation_wait: "Waiting for continuous recheck",
    resume_pending: "Resume failure session",
    recovered: "Recovery complete",
    needs_operator: "Waiting for human",
    execution_failed: "Execution failed",
    failed: "Abnormal termination",
    cancelled: "Aborted",
    exhausted: "Attempts exhausted",
    deduplicated: "Duplicate strategy",
  };
  return labels[key] || key || "Running";
}

function statusTone(status: unknown) {
  const value = String(status || "").toLowerCase();
  if (["completed", "success", "recovered"].includes(value)) return "success";
  if (["failed", "error"].includes(value)) return "danger";
  if (["blocked", "unresolved", "warning", "cancelled", "awaiting_approval"].includes(value)) return "warning";
  if (["running", "queued", "resume_pending", "cancelling"].includes(value)) return "running";
  return "";
}

function compactJson(value: unknown, limit = 1600) {
  if (value === undefined || value === null || value === "") return "";
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return text.length > limit ? `${text.slice(0, limit)}\n...` : text;
}

function targetLabel(value: any, fallback = "-") {
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (!value || typeof value !== "object") return fallback;
  if (value.workload_name) return `${value.workload_type || value.kind || "Workload"}/${value.workload_name}`;
  if (value.pod_name) return `Pod/${value.pod_name}`;
  if (value.name) return `${value.kind || value.type || "Resource"}/${value.name}`;
  return fallback;
}

function eventIcon(event: any, active: boolean) {
  const tone = event?.level || statusTone(event?.change_status || event?.step_status || event?.stage);
  if (active && ACTIVE_EVENT_STAGES.has(String(event?.stage))) return <Loader2 className="spin" size={12} />;
  if (tone === "error" || tone === "danger") return <AlertTriangle size={12} />;
  if (tone === "warning") return <AlertTriangle size={12} />;
  if (tone === "success") return <CheckCircle2 size={12} />;
  return <Clock3 size={12} />;
}

function traceKind(event: any) {
  const text = `${event?.type || ""} ${event?.stage || ""} ${event?.phase || ""} ${event?.tool || ""}`.toLowerCase();
  if (/approval|approved|pre-execute/.test(text)) return "APPROVAL";
  if (/recovery|verify|verification|readback|rollout/.test(text)) return "VERIFY";
  if (/bash|shell|execute|change|mutation|patch|tool/.test(text)) return "TOOL";
  if (/skill/.test(text) || String(event?.plugin_id || "").includes("skill")) return "SKILL";
  if (/llm|diagnos|root_cause|planning|reason/.test(text)) return "THINK";
  if (/evidence|collect|context|log|event|inventory/.test(text)) return "CONTEXT";
  if (/goal|round|agent|job|fork|resume|child/.test(text)) return "AGENT";
  return "EVENT";
}

function tracePlugin(event: any) {
  if (event?.plugin_id) return String(event.plugin_id);
  return ({
    CONTEXT: "opsforge.context-compaction", THINK: "opsforge.deepseek-planner", SKILL: "opsforge.skill-router",
    APPROVAL: "opsforge.approval-gate", TOOL: "opsforge.kubernetes-executor", VERIFY: "opsforge.recovery-verifier",
    AGENT: "opsforge.goal-round-driver", EVENT: "opsforge.session-events",
  } as Record<string, string>)[traceKind(event)];
}

function phaseIndex(stage: unknown) {
  const value = String(stage || "");
  if (["queued", "starting", "attempt", "release_gate", "collecting_priority_logs", "pod_logs_collected", "pod_logs_unavailable", "collecting_evidence", "collecting_evidence_done"].includes(value)) return 0;
  if (["log_triage_done", "diagnosing", "diagnosis_waiting", "root_cause_diagnosing", "llm_planning", "llm_planning_done", "llm_planning_failed", "skill_router_processing", "skill_router_done", "skill_router_timeout", "skill_router_failed", "deterministic_replan_start", "deterministic_replan", "deterministic_replan_done", "deterministic_replan_timeout", "deterministic_replan_failed", "root_cause_diagnosed", "diagnosis_done", "skill_routed", "skill_evidence_refreshed", "step_start", "step_waiting", "step_done", "replanning", "strategy_switch", "summarizing", "needs_operator", "continuation_wait", "resume_pending"].includes(value)) return 1;
  if (["execution_preflight", "execution_preflight_done", "execution_permission_blocked", "awaiting_change_approval", "change_approval_received", "change_approved", "change_start", "change_waiting", "change_done"].includes(value)) return 2;
  if (["verifying", "verification_done", "recovered"].includes(value)) return 3;
  return 1;
}

function completedPhase(stage: unknown) {
  const value = String(stage || "");
  if (["verification_done", "recovered"].includes(value)) return 3;
  if (["change_done", "verifying"].includes(value)) return 2;
  if (["pod_logs_collected", "collecting_evidence_done"].includes(value)) return 0;
  if (["root_cause_diagnosed", "diagnosis_done", "strategy_switch", "execution_preflight", "execution_preflight_done", "execution_permission_blocked", "awaiting_change_approval", "change_approval_received", "change_approved", "change_start", "change_waiting"].includes(value)) return 1;
  return -1;
}

function permissionGuidance(value: any) {
  if (value?.permission_guidance) return value.permission_guidance;
  if (value?.result?.permission_guidance) return value.result.permission_guidance;
  if (value?.operator_steps?.summary) return value.operator_steps;
  return null;
}

function changeLabel(change: any) {
  const labels: Record<string, string> = {
    create_pvc: "Create missing PVC", create_pv: "Create static PV", expand_pvc: "Expand PVC",
    patch_workload_volume: "Fix volume references", patch_workload: "Modify Workload Config",
    recreate_pod: "Recreate abnormal Pod", restart: "Rolling restart", cordon_node: "Cordon node",
    patch_workload_runtime_security: "Fix runtime permissions",
    patch_service_account: "Correct ServiceAccount", create_configmap: "Recover ConfigMap",
    db_restart_instance: "Restart database instance", db_kill_session: "Terminate database session",
    db_expand_storage: "Expand database storage", db_failover: "Database primary/standby failover",
    db_apply_parameter: "Adjust database parameters", vm_restart_service: "Restart host service",
    vm_reboot: "Restart VM", vm_expand_disk: "Expand VM disk",
    vm_run_approved_script: "Run approved host script", vm_snapshot: "Create VM snapshot",
    middleware_rebalance: "Middleware rebalance", storage_expand_volume: "Expand enterprise storage volume",
    network_apply_policy: "Adjust network policy", network_switch_route: "Switch network route",
    network_update_load_balancer: "Adjust load balancer / DNS", network_restore_interface: "Restore interface / link",
    infra_run_approved_action: "Run approved infrastructure action",
  };
  return labels[String(change?.type || "")] || change?.type || "Infrastructure change";
}

function PermissionCard({ guidance }: { guidance: any }) {
  if (!guidance) return null;
  return <div className="ops-permission-card">
    <b>Permission block, not a stuck diagnosis</b>
    <p>{guidance.summary || "The current identity lacks permission to submit this Kubernetes change."}</p>
    {asList(guidance.do_this).map((item: any, index: number) => <span key={`${item}-${index}`}><i>{index + 1}</i>{String(item)}</span>)}
    {asList(guidance.minimal_resources).length > 0 && <small>Minimal resource scope: {asList(guidance.minimal_resources).join(", ")}</small>}
  </div>;
}

function progressPercent(job: any) {
  const status = String(job?.status || "");
  if (["completed"].includes(status)) return 100;
  if (["failed", "cancelled", "unresolved", "blocked"].includes(status)) return 100;
  const events = asList(job?.events);
  const weighted = events.reduce((total, event) => {
    const stage = String(event?.stage || "");
    if (stage.endsWith("_done") || stage === "recovered") return total + 14;
    if (stage === "change_start" || stage === "step_start" || stage === "verifying") return total + 8;
    return total + 4;
  }, 4);
  return Math.max(8, Math.min(96, weighted));
}

function renderEventDetails(event: any) {
  const evidence = event?.evidence_summary;
  const stepResult = event?.step_result;
  const change = event?.change;
  const changeResult = event?.change_result;
  const verification = event?.verification;
  const releaseGate = event?.release_gate;
  const guidance = permissionGuidance(changeResult);
  const logs = asList(stepResult?.logs_tail);
  const priorityExcerpts = asList(event?.priority_excerpts);
  const logErrors = event?.log_errors && typeof event.log_errors === "object"
    ? Object.entries(event.log_errors)
    : [];
  const elapsedSeconds = Number(event?.elapsed_seconds);
  const remainingSeconds = Number(event?.remaining_seconds);
  const hasDeadlineProgress = Number.isFinite(elapsedSeconds) && Number.isFinite(remainingSeconds);
  const timeoutSeconds = Number(event?.timeout_seconds);
  return (
    <>
      {evidence && (
        <div className="ops-event-chips">
          <span>logs {evidence.logs ?? 0}</span><span>events {evidence.events ?? 0}</span><span>svc {evidence.services ?? 0}</span><span>storage {evidence.storage ?? 0}</span>
          {evidence.selected_pod && <span>Pod {evidence.selected_pod}</span>}
          {evidence.transport && <span>Channel {evidence.transport}</span>}
          {Number(evidence.priority_log_errors || 0) > 0 && <span className="hot">ERROR {evidence.priority_log_errors}</span>}
          {Number(evidence.priority_log_warnings || 0) > 0 && <span>WARNING {evidence.priority_log_warnings}</span>}
          {evidence.node && <span>node {evidence.node}</span>}
          {evidence.error && <span className="hot">Evidence error</span>}
          {evidence.enrichment_error && <span>Supplementary evidence partially failed</span>}
        </div>
      )}
      {(event?.selected_pod || event?.transport || event?.log_content_bytes) && (
        <div className="ops-event-chips">
          {event.selected_pod && <span>Pod {event.selected_pod}</span>}
          {event.transport && <span>Channel {event.transport}</span>}
          {event.log_content_bytes > 0 && <span>Log {event.log_content_bytes} bytes</span>}
          {event.error_count > 0 && <span className="hot">ERROR {event.error_count}</span>}
          {event.warning_count > 0 && <span>WARNING {event.warning_count}</span>}
        </div>
      )}
      {priorityExcerpts.length > 0 && (
        <div className="ops-event-details">
          {priorityExcerpts.map((item: any, index: number) => (
            <details open={index === 0} key={`${item?.container || "container"}-${item?.stream || "stream"}-${index}`}>
              <summary>
                {item?.container || "container"} · {item?.stream || "current"}
                {Number(item?.error_count || 0) > 0 ? ` · ERROR ${item.error_count}` : ""}
                {Number(item?.warning_count || 0) > 0 ? ` · WARNING ${item.warning_count}` : ""}
              </summary>
              <pre>{String(item?.excerpt || "No log excerpt to display")}</pre>
            </details>
          ))}
        </div>
      )}
      {logErrors.length > 0 && (
        <div className="ops-event-details">
          <small className="danger-text">Log API error</small>
          <pre>{compactJson(Object.fromEntries(logErrors), 1800)}</pre>
        </div>
      )}
      {releaseGate && (
        <div className="ops-event-chips">
          <span>Risk {releaseGate.risk_score ?? releaseGate.risk_level ?? "-"}</span>
          <span>{releaseGate.allowed === false ? "Blocked by gate" : "Gate passed"}</span>
        </div>
      )}
      {stepResult && (
        <div className="ops-event-details">
          <span>{stepResult.status || "completed"} · {stepResult.finished_at ? formatTime(stepResult.finished_at) : "just now"}</span>
          {asList(stepResult.artifacts).length > 0 && <small>Evidence: {asList(stepResult.artifacts).join(" / ")}</small>}
          {logs.length > 0 && <pre>{logs.join("\n")}</pre>}
        </div>
      )}
      {change && (
        <div className="ops-event-details">
          <span>{change.type || "change"} · {targetLabel(change.target, change.namespace || "-")}</span>
          {change.patch && <pre>{compactJson(change.patch, 900)}</pre>}
          {change.manifest && <pre>{compactJson(change.manifest, 1400)}</pre>}
          {change.command && <pre>{compactJson(change.command, 1400)}</pre>}
        </div>
      )}
      {changeResult && (
        <div className="ops-event-details">
          <span>{changeResult.status || "completed"}</span>
          {changeResult.error && <small className="danger-text">{changeResult.error}</small>}
          <PermissionCard guidance={guidance} />
          {changeResult.result_preview && <details><summary>View raw API Receipt</summary><pre>{changeResult.result_preview}</pre></details>}
        </div>
      )}
      {verification && (
        <div className="ops-event-details">
          <span>{verification.status || "verified"} · {verification.recovered === true ? "Recovered" : verification.recovered === false ? "Not recovered" : "Recovery not yet proven"}</span>
          <small>{verification.message || verification.proof || "Verification complete"}</small>
        </div>
      )}
      {event?.alternative_plan_count !== undefined && <div className="ops-event-chips"><span>Candidate strategies {event.alternative_plan_count}</span></div>}
      {event?.waiting_on && (
        <div className="ops-event-chips">
          <span>Waiting: {event.waiting_on}</span>
          {hasDeadlineProgress ? (
            <>
              <span>Elapsed {Math.max(0, Math.round(elapsedSeconds))} s</span>
              <span>Remaining {Math.max(0, Math.ceil(remainingSeconds))} s until breaker trips</span>
            </>
          ) : Number.isFinite(timeoutSeconds) ? (
            <span>Hard timeout cap {Math.max(1, Math.round(timeoutSeconds))} s</span>
          ) : (
            <span>Waiting for backend stage receipt</span>
          )}
        </div>
      )}
      {event?.timed_out_stage && <div className="ops-event-chips"><span className="danger-text">Terminated slow call: {event.timed_out_stage}</span></div>}
    </>
  );
}

export function OpsJobProgress({
  job,
  onCancel,
  compact = false,
}: {
  job: any;
  onCancel?: () => void | Promise<void>;
  compact?: boolean;
}) {
  const [liveJob, setLiveJob] = useState(job);
  const [pollFailures, setPollFailures] = useState(0);
  const [followupJob, setFollowupJob] = useState<any>(null);
  const [followupError, setFollowupError] = useState("");
  const [followupApprovals, setFollowupApprovals] = useState<Record<string, boolean>>({});
  const [stepApprovalChecked, setStepApprovalChecked] = useState(false);
  const [stepApprovalBusy, setStepApprovalBusy] = useState(false);
  const [stepApprovalError, setStepApprovalError] = useState("");
  const eventListRef = useRef<HTMLDivElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const currentJob = liveJob || job;
  const active = ACTIVE_STATUSES.has(String(currentJob?.status || ""));
  const events = asList(currentJob?.events);
  const result = currentJob?.result || {};
  const continuation = result?.continuation_context || {};
  const lineageAttempts = asList(continuation?.attempts);
  const steps = asList(result.steps);
  const changes = asList(result.results);
  const nextSteps = useMemo(
    () => asList(result?.next_steps || result?.verification?.next_steps || result?.ai_summary?.next_steps)
      .map((item: any) => String(item || "").trim())
      .filter(Boolean)
      .slice(0, 6),
    [result?.next_steps, result?.verification?.next_steps, result?.ai_summary?.next_steps],
  );
	  const followups = useMemo(() => {
	    const seen = new Set<string>();
	    return [...asList(result?.alternative_plans), ...asList(result?.ai_summary?.followup_plans)].filter((plan: any) => {
	      const fingerprint = JSON.stringify({ target: plan?.target, changes: plan?.changes, title: plan?.title });
	      const hasNextStep = asList(plan?.changes).length || asList(plan?.steps).length || asList(plan?.operator_steps).length;
	      if (!hasNextStep || seen.has(fingerprint)) return false;
	      seen.add(fingerprint);
	      return true;
	    }).slice(0, 3);
  }, [result?.alternative_plans, result?.ai_summary?.followup_plans]);
  const latestEvents = events.slice(compact ? -10 : -24);
  const percent = progressPercent(currentJob);
  const statusClass = statusTone(currentJob?.status);
  // A remediation can legitimately start a second evidence pass after the
  // first diagnosis creates a safer plan. The four-step tracker represents
  // overall closure, so it must never jump backwards to step 1 merely because
  // the current strategy is recollecting evidence.
  const currentPhase = Math.max(
    phaseIndex(currentJob?.stage || latestEvents.at(-1)?.stage),
    ...events.map((event: any) => phaseIndex(event?.stage)),
  );
  const completedThrough = Math.max(-1, ...events.map((event: any) => completedPhase(event?.stage)));
  const pendingApproval = currentJob?.pending_approval;
  const harness = currentJob?.harness || {};

  useEffect(() => {
    setLiveJob(job);
    setPollFailures(0);
  }, [job?.id]);

  useEffect(() => {
    setStepApprovalChecked(false);
    setStepApprovalError("");
  }, [pendingApproval?.approval_id, pendingApproval?.change_fingerprint]);

  useEffect(() => {
    const list = eventListRef.current;
    if (list) list.scrollTo({ top: list.scrollHeight, behavior: active ? "smooth" : "auto" });
    bottomRef.current?.scrollIntoView({ block: "nearest", behavior: active ? "smooth" : "auto" });
  }, [latestEvents.length, currentJob?.stage, currentJob?.status, pendingApproval?.change_index, active]);

  useEffect(() => {
    if (!active || !currentJob?.id) return;
    const delay = Math.min(15000, 1200 * (2 ** Math.min(pollFailures, 3)));
    const timer = window.setTimeout(async () => {
      try {
        setLiveJob(await apiGet(`/api/ops/jobs/${encodeURIComponent(currentJob.id)}`));
        setPollFailures(0);
      } catch (error: any) {
        setPollFailures((count) => {
          const next = count + 1;
          if (next === 3) {
            setLiveJob((current: any) => ({
              ...current,
              message: `Status API temporarily unreachable; will keep retrying: ${error.message}`,
              updated_at: new Date().toISOString(),
              events: [...asList(current?.events), {
                timestamp: new Date().toISOString(),
                stage: "poll_retry",
                level: "warning",
                message: `Failed to read the job status API repeatedly; keeping the failure session and retrying with backoff: ${error.message}`,
              }],
            }));
          }
          return next;
        });
      }
    }, delay);
    return () => window.clearTimeout(timer);
  }, [active, currentJob?.id, currentJob?.updated_at, currentJob?.events?.length, pollFailures]);

  async function runFollowup(plan: any, highRisk: boolean, approvalKey: string) {
    setFollowupError("");
    const followupChanges = asList(plan.changes);
    const enrichedPlan = {
      ...plan,
      cluster: plan.cluster || currentJob?.cluster,
      cluster_id: plan.cluster_id || currentJob?.cluster_id,
      namespace: plan.namespace || currentJob?.namespace,
      target: targetLabel(plan.target || currentJob?.target),
      source: plan.source || currentJob?.source,
      high_risk_confirmed: highRisk ? Boolean(followupApprovals[approvalKey]) : Boolean(plan.high_risk_confirmed),
      operator_force_execute: true,
      stepwise_confirmation: followupChanges.length > 0,
      operator_override_reason: highRisk ? "Operator reviewed the alternative strategy and explicitly confirmed execution despite high risk" : "Operator confirmed the alternative strategy in execution results",
      continuation_context: plan.continuation_context || result.continuation_context || {},
    };
    try {
      setFollowupJob(await apiPost("/api/ops/jobs", {
        plan: enrichedPlan,
        confirm: true,
        autonomous: false,
        high_risk_confirmed: Boolean(enrichedPlan.high_risk_confirmed || highRisk),
        operator_force_execute: true,
        allow_high_risk_after_confirmation: true,
        stepwise_confirmation: followupChanges.length > 0,
        operator_override_reason: enrichedPlan.operator_override_reason || "Operator confirmed executing the alternative strategy",
      }));
    } catch (error: any) {
      setFollowupError(error.message);
    }
  }

  async function approveStep() {
    if (!currentJob?.id || !pendingApproval?.change_index || !stepApprovalChecked) return;
    setStepApprovalBusy(true);
    setStepApprovalError("");
    try {
      setLiveJob(await apiPost(`/api/ops/jobs/${encodeURIComponent(currentJob.id)}/approve-step`, {
        change_index: pendingApproval.change_index,
        approval_id: pendingApproval.approval_id,
        change_fingerprint: pendingApproval.change_fingerprint,
        confirm: true,
        comment: "Operator reviewed this step's target, diff, risk, and rollback method",
      }));
    } catch (error: any) {
      setStepApprovalError(error.message);
    } finally {
      setStepApprovalBusy(false);
    }
  }

  return (
    <div className={classNames("ops-job", compact && "compact")}>
      <div className="ops-job-status">
        <span className={classNames("job-dot", active && "active", statusClass)} />
        <div>
          <strong>{currentJob?.message || stageLabel(currentJob?.stage)}</strong>
          <small>{currentJob?.status || "running"} · {stageLabel(currentJob?.stage)} · Backend {currentJob?.worker_build_version || "unknown"} · Failure chain {currentJob?.lineage_attempt || currentJob?.attempt || 0} rounds · {currentJob?.continuous_until_recovered ? "Until recovery verification succeeds or a human aborts" : `Task attempt cap ${currentJob?.max_attempts || 1} rounds`}</small>
        </div>
        {active && onCancel && <button className="ghost tiny" onClick={onCancel}><Square size={13} />Abort</button>}
      </div>
      <div className="ops-live-progress" aria-label={`Execution progress ${percent}%`}>
        <i style={{ width: `${percent}%` }} />
      </div>
      <div className="ops-phase-track" aria-label="Ops execution phases">
        {EXECUTION_PHASES.map((label, index) => {
          const finished = index < currentPhase || index <= completedThrough || (TERMINAL_STATUSES.has(String(currentJob?.status)) && index <= currentPhase);
          return <div className={classNames(finished && "done", index === currentPhase && active && "active")} key={label}>
            <i>{finished ? <CheckCircle2 size={11} /> : index + 1}</i><span>{label}</span>
          </div>;
        })}
      </div>
      {pendingApproval && currentJob?.status === "awaiting_approval" && <div className="ops-step-approval-card">
        <header><span>Failure chain {pendingApproval.lineage_attempt || currentJob?.lineage_attempt || 1} rounds · Step {pendingApproval.change_index}/{pendingApproval.changes_total} </span><strong>{changeLabel({ type: pendingApproval.action })}</strong><em>{pendingApproval.risk || "medium"}</em></header>
        <div className="ops-step-approval-target"><span>Will modify</span><b>{targetLabel(pendingApproval.target)}</b></div>
        <p>{pendingApproval.reason || "Waiting for operator to confirm this step."}</p>
        <div className="ops-step-rollback"><span>Rollback method</span><b>{pendingApproval.rollback || "Restore pre-change configuration"}</b></div>
        {(pendingApproval.patch || pendingApproval.manifest) && <details open><summary>View this step's config diff</summary><pre>{compactJson(pendingApproval.patch || pendingApproval.manifest, 5000)}</pre></details>}
        {pendingApproval.command && <details open><summary>Full command to execute</summary><pre>{compactJson(pendingApproval.command, 20000)}</pre><small>Target: {pendingApproval.node_name ? `Node/${pendingApproval.node_name}` : pendingApproval.pod_name ? `Pod/${pendingApproval.pod_name}${pendingApproval.container_name ? `/${pendingApproval.container_name}` : ""}` : "OpsForge runtime"} · Timeout {pendingApproval.timeout_seconds || 120}s</small></details>}
        <small>Approval credential {String(pendingApproval.approval_id || "").slice(-12)} · Change fingerprint {pendingApproval.change_fingerprint}</small>
        <label><input type="checkbox" checked={stepApprovalChecked} onChange={(event) => setStepApprovalChecked(event.target.checked)} />I have reviewed this step's target, diff, risk, and rollback method</label>
        <button className="primary" onClick={approveStep} disabled={!stepApprovalChecked || stepApprovalBusy}><ShieldCheck size={14} />{stepApprovalBusy ? "Submitting confirmation..." : `Confirm execution of step ${pendingApproval.change_index} `}</button>
        {stepApprovalError && <div className="error-box">{stepApprovalError}</div>}
      </div>}
      <div className="ops-live-grid">
        <div><span>Target</span><strong>{targetLabel(currentJob?.target, currentJob?.id || "-")}</strong></div>
        <div><span>Cluster/Namespace</span><strong>{currentJob?.cluster || "-"} / {currentJob?.namespace || "-"}</strong></div>
        <div><span>Operator</span><strong>{currentJob?.operator || "system"}</strong></div>
        <div><span>Updated</span><strong>{formatTime(currentJob?.updated_at)}</strong></div>
        <div><span>Execute Harness</span><strong>{harness.version || "legacy"} · checkpoint {harness.checkpoint_seq || 0}</strong></div>
        <div><span>Completion verdict</span><strong>{harness.completion?.recovered === true ? "Verified recovery" : harness.stuck_detected ? "Stalled; strategy switched" : "Continuous verification"}</strong></div>
      </div>
      {!active && result?.verification && result.verification.recovered !== true && <div className="ops-blocked-guidance">
        <b>Failure closed loop still open</b>
        <p>No clear recovery evidence has been obtained. The system never treats unknown status as success; continue with the differentiated plans below or the external steps until recovery verification clearly passes.</p>
      </div>}
      {lineageAttempts.length > 0 && <details className="ops-lineage-history">
        <summary>Same failure chain executed {lineageAttempts.length} rounds, view failed plans and switch rationale</summary>
        <div>{lineageAttempts.map((attempt: any, index: number) => <span key={`${attempt.fingerprint || attempt.strategy}-${index}`}>
          <i>{attempt.attempt || index + 1}</i>
          <b>{attempt.strategy || `Strategy ${index + 1}`}</b>
          <em className={statusTone(attempt.recovered === true ? "completed" : attempt.status)}>{attempt.recovered === true ? "Recovered" : attempt.status || "Not recovered"}</em>
          <small>{attempt.outcome || "No recovery evidence was obtained this round."}</small>
          {asList(attempt.actions).length > 0 && <code>{asList(attempt.actions).join(" · ")}</code>}
        </span>)}</div>
      </details>}
      <div className="ops-event-list" ref={eventListRef}>
        {latestEvents.map((event: any, index: number) => {
          const isCurrent = active && index === latestEvents.length - 1;
          return (
            <div className={classNames("ops-event", event.level, isCurrent && "current")} key={`${event.timestamp}-${event.stage}-${index}`}>
              <span className="ops-event-dot">{eventIcon(event, isCurrent)}</span>
              <div>
                <header><strong>{stageLabel(event.stage)}</strong><small>{formatTime(event.timestamp)}</small></header>
                <p>{event.message || "-"}</p>
                <div className="ops-event-trace"><b>{traceKind(event)}</b><code>{tracePlugin(event)}</code>{(event.tool || event.data?.model_profile_id) && <code>{event.tool || `model:${event.data.model_profile_id}`}</code>}</div>
                {renderEventDetails(event)}
              </div>
            </div>
          );
        })}
        <div ref={bottomRef} />
      </div>
      {(steps.length > 0 || changes.length > 0 || result.verification) && (
        <div className="ops-result-grid">
          {steps.length > 0 && (
            <section className="ops-result-section">
              <h4><TerminalSquare size={13} />Diagnostic evidence</h4>
              {steps.map((step: any, index: number) => (
                <article key={`${step.id || step.title}-${index}`}>
                  <b>{step.title || step.name || `Step ${index + 1}`}</b><span className={statusTone(step.status)}>{step.status || "completed"}</span>
                  {asList(step.logs).length > 0 && <pre>{asList(step.logs).slice(-8).join("\n")}</pre>}
                </article>
              ))}
            </section>
          )}
          {changes.length > 0 && (
            <section className="ops-result-section">
              <h4><FileText size={13} />Change receipt</h4>
              {changes.map((item: any, index: number) => (
                <article key={`${item.status || "change"}-${index}`}>
                  <b>{changeLabel(item.change)} · {item.change?.workload_type || item.change?.kind || "resource"}/{item.change?.workload_name || item.change?.name || item.change?.pvc_name || "-"}</b>
                  <span className={statusTone(item.status)}>{item.status || "completed"}</span>
                  <p>{item.change?.reason || (item.status === "failed" ? "Kubernetes API did not accept the change." : "Kubernetes API returned the change receipt.")}</p>
                  <PermissionCard guidance={permissionGuidance(item)} />
                  {item.result && <details><summary>View raw API Receipt</summary><pre>{compactJson(item.result, 1100)}</pre></details>}
                </article>
              ))}
            </section>
          )}
          {result.verification && (
            <section className="ops-result-section ops-verification">
              <h4><CheckCircle2 size={13} />Recovery Verification</h4>
              <article>
                <b>{result.verification.status || "verified"}</b>
                <span className={result.verification.recovered === true ? "success" : "warning"}>{result.verification.recovered === true ? "Recovered" : result.verification.recovered === false ? "Not recovered" : "Not yet proven"}</span>
                <p>{result.verification.message || result.verification.proof || "Verification complete"}</p>
                {asList(result.verification?.criteria?.evaluations).length > 0 && <div className="ops-verification-proof">
                  {asList(result.verification.criteria.evaluations).map((criterion: any, index: number) => <span className={criterion.passed === true ? "passed" : criterion.passed === false ? "failed" : "unknown"} key={`${criterion.criterion}-${index}`}><i>{criterion.passed === true ? "✓" : criterion.passed === false ? "×" : "?"}</i><b>{criterion.criterion}</b><small>{criterion.proof}</small></span>)}
                </div>}
                <small className="ops-verification-meta">{result.verification.new_pod_lineage_verified === false ? "Not yet proven: new Pod identity" : "New Pod / Current revision verified"} · {result.verification.stability_verified ? `Stability window ${result.verification.stability_seconds || 0}s passed` : `Verified ${result.verification.attempts || 1} times`}</small>
              </article>
            </section>
          )}
        </div>
      )}
      {result?.ai_summary?.content && <div className="ops-conclusion"><b>AI execution conclusion</b><p>{result.ai_summary.content}</p></div>}
      {nextSteps.length > 0 && (
        <div className="ops-next-steps">
          <b>What to do next</b>
          {nextSteps.map((item, index) => <span key={`${item}-${index}`}><i>{index + 1}</i>{item}</span>)}
        </div>
      )}
      {(result?.blocked_reason || asList(result?.operator_steps).length > 0) && (
        <div className="ops-blocked-guidance">
          <b>{result.executed ? "Why this round has not recovered" : "Why no change was executed this round"}</b>
          <p>{result.blocked_reason || result?.verification?.blocked_reason || "No change evidence satisfying the safety gate was produced."}</p>
          {asList(result.operator_steps || result?.verification?.operator_steps).map((item: any, index: number) => <span key={`${item}-${index}`}><i>{index + 1}</i>{String(item)}</span>)}
        </div>
      )}
      {followups.length > 0 && !followupJob && (
        <div className="ops-followups">
          <b>Confirmable next-step strategies</b>
	          {followups.map((plan: any, index: number) => {
	            const planChanges = asList(plan.changes);
	            const highRisk = planChanges.some((change: any) => change.risk === "high" || change.auto_allowed === false || change.requires_high_risk_confirmation);
	            const risk = planChanges.length ? highRisk ? "High risk" : "Controlled" : "Read-only diagnosis";
	            const approvalKey = String(plan.id || plan.title || index);
	            const previousAttempt = plan.previous_attempt || plan.continuation_context?.last_failure || continuation?.last_failure;
	            return (
	              <article key={`${plan.title || "followup"}-${index}`}>
	                <div><strong>{plan.title || `Alternative strategy ${index + 1}`}</strong><span>{risk} · {planChanges.length} changes</span></div>
	                <p>{plan.summary || plan.reason || "Differentiated remediation strategy generated from the previous round's evidence."}</p>
	                {previousAttempt && <div className="ops-followup-difference"><b>Why the plan changed</b><span>Previous round: {previousAttempt.strategy || "Previous strategy"}</span><small>{previousAttempt.outcome || "Recovery verification failed; this round must change the action, target parameters, or root cause hypothesis."}</small></div>}
	                {planChanges.length > 0 ? <div className="ops-followup-change-list">{planChanges.map((change: any, changeIndex: number) => <span key={`${change.type}-${changeIndex}`}><i>{changeIndex + 1}</i><b>{changeLabel(change)}</b><em>{change.workload_type || change.kind || "resource"}/{change.workload_name || change.name || change.pvc_name || targetLabel(plan.target)}</em><small>{change.reason || "Verified against the recovery criteria after execution."}</small></span>)}</div> : <div className="ops-followup-verification"><b>Next diagnosis</b>{asList(plan.steps || plan.operator_steps).slice(0, 4).map((step: any, stepIndex: number) => <span key={`${step?.title || step}-${stepIndex}`}><i>{stepIndex + 1}</i>{String(step?.description || step?.title || step)}</span>)}</div>}
	                {asList(plan.verification_plan).length > 0 && <div className="ops-followup-verification"><b>Post-execution verification</b>{asList(plan.verification_plan).slice(0, 4).map((item: any, verifyIndex: number) => <span key={`${item}-${verifyIndex}`}><i>{verifyIndex + 1}</i>{String(item)}</span>)}</div>}
	                {highRisk && <label className="toggle danger-toggle"><input type="checkbox" checked={Boolean(followupApprovals[approvalKey])} onChange={(event) => setFollowupApprovals((current) => ({ ...current, [approvalKey]: event.target.checked }))} />Confirm execution even at high risk</label>}
	                <button className="primary" onClick={() => runFollowup(plan, highRisk, approvalKey)} disabled={highRisk && !followupApprovals[approvalKey]}><ShieldCheck size={13} />{planChanges.length ? "Confirm and execute" : "Start next diagnosis round"}</button>
	              </article>
	            );
	          })}
        </div>
      )}
      {followupJob && <OpsJobProgress job={followupJob} compact={compact} />}
      {followupError && <div className="error-box">{followupError}</div>}
    </div>
  );
}


/**
 * Shared human-in-the-loop operation surface used by chat and inspection.
 * It only submits the normalized OpsPlan contract and never constructs a
 * Kubernetes command in the browser.
 */
export function OpsPlanPanel({ plan, autonomous = false }: { plan: OpsPlan; autonomous?: boolean }) {
  const [reviewed, setReviewed] = useState(false);
  const [forceApproved, setForceApproved] = useState(false);
  const [job, setJob] = useState<any>(null);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [serverRequiresHighRisk, setServerRequiresHighRisk] = useState(false);
  const active = job && ACTIVE_STATUSES.has(job.status);
  const changes = useMemo(() => asList(plan?.changes), [plan]);
  const hypotheses = useMemo(
    () => asList(plan?.root_cause_candidates || plan?.root_cause_hypotheses).slice(0, 3),
    [plan],
  );
  const operatorSkills = useMemo(() => asList(plan?.operator_skills), [plan]);
  const skillChain = useMemo(() => asList(plan?.skill_execution_chain?.steps), [plan]);
  const skillEvidenceStages = useMemo(() => asList(plan?.skill_evidence_plan), [plan]);
  const strategyDecision = plan?.permission_strategy_decision || {};
  const planTarget = targetLabel(plan?.target, "Target object");
  const requiresHighRisk = useMemo(
    () => serverRequiresHighRisk || Boolean(plan?.requires_high_risk_confirmation) || changes.some((change: any) => change.risk === "high" || change.auto_allowed === false || change.requires_high_risk_confirmation || HIGH_RISK_ACTIONS.has(String(change.type || change.action || ""))),
    [changes, plan?.requires_high_risk_confirmation, serverRequiresHighRisk],
  );
  const evidenceReason = plan?.evidence_gap || plan?.reason || plan?.message || "Currently missing direct evidence that a Kubernetes change definitively beats the alternatives.";
  const riskPreview = changes.length
    ? `${changes.length} changes; highest risk ${requiresHighRisk ? "high, requires manual double confirmation" : "medium/low, controlled execution allowed"}`
    : "This round does not modify the cluster directly; it first collects logs, Events, Workload, Service, storage and node evidence, then replans.";

  async function execute() {
    setError("");
    if (!reviewed) {
      setError("First complete step 1 : review the target, diagnostic steps, and proposed changes.");
      return;
    }
    if (requiresHighRisk && !forceApproved) {
      setError("This plan contains high-risk actions. Complete step 2, then check the red 'Confirm execution even at high risk' box.");
      return;
    }
    setSubmitting(true);
    const executionPlan = {
      ...plan,
      target: planTarget,
      stepwise_confirmation: changes.length > 0,
      high_risk_confirmed: requiresHighRisk ? forceApproved : Boolean(plan?.high_risk_confirmed),
      operator_force_execute: true,
      operator_override_reason: requiresHighRisk && forceApproved ? "Operator read the risk preview and confirmed execution" : plan?.operator_override_reason,
    };
    try {
      setJob(await apiPost("/api/ops/jobs", {
        plan: executionPlan,
        confirm: true,
        autonomous,
        high_risk_confirmed: executionPlan.high_risk_confirmed,
        operator_force_execute: executionPlan.operator_force_execute,
        allow_high_risk_after_confirmation: Boolean(requiresHighRisk && forceApproved),
        operator_override_reason: executionPlan.operator_override_reason || "",
        stepwise_confirmation: executionPlan.stepwise_confirmation,
      }));
    }
    catch (executeError: any) {
      const message = executeError.message || "Failed to submit ops task";
      if (/High risk|Double confirmation|high.risk/i.test(message)) {
        setServerRequiresHighRisk(true);
        setForceApproved(false);
        setError('The backend risk gate identified high-risk actions. Complete the red step 2 confirmation, then click "Double-confirm and execute changes".');
      } else setError(message);
    } finally { setSubmitting(false); }
  }

  async function cancel() {
    if (!job?.id) return;
    try { setJob(await apiPost(`/api/ops/jobs/${encodeURIComponent(job.id)}/cancel`, {})); }
    catch (cancelError: any) { setError(cancelError.message); }
  }

  return <div className="ops-plan-card">
    <div className="ops-plan-heading"><div><span>Controlled ops plan</span><strong>{plan.title || planTarget}</strong>{plan.planning_engine && <small>{plan.step_source === "llm_evidence_expert" ? "AI expert dynamic path" : "Deterministic Runbook fallback"} · {plan.planning_engine}</small>}</div><span className={classNames("severity", changes.length ? "hot" : "")}>{changes.length ? `${changes.length} changes` : "Read-only diagnosis"}</span></div>
    <p className="ops-plan-summary">{plan.summary}</p>
    {plan.preview_mode === "live_evidence_ai" && <div className="ops-live-preview-proof">
      <div><span>Dry Run source</span><strong>Live evidence + AI dynamic planning + Skill memory</strong></div>
      <div><span>Evidence coverage</span><strong>{Number(plan.evidence_summary?.events || 0)} Events · {Number(plan.evidence_summary?.log_streams || 0)} log streams · {Number(plan.evidence_summary?.storage_objects || 0)} storage objects</strong></div>
      <div><span>Primary root cause</span><strong>{asList(plan.root_cause_hypotheses)[0]?.title || plan.planning?.selected_runbook || "Evidence still converging"}</strong></div>
      <div><span>Target lock</span><strong>{planTarget} · Cross-object changes not allowed</strong></div>
    </div>}
    <div className={classNames("ops-risk-note", requiresHighRisk && "hot")}>
      <b>{changes.length ? "Algorithm change preview" : "Why no direct change yet"}</b>
      <span>{changes.length ? `Will modify ${changes.map((change: any) => `${change.workload_type || change.kind || "resource"}/${change.workload_name || change.name || planTarget}`).join(", ")}. ${riskPreview}. Will continue verifying after execution Ready, restart count, Events and error rate.` : `${evidenceReason} Rationale: SRE gate requires "root cause evidence -> Minimal change -> rollback-capable -> verifiable" closed loop; changing configuration directly with insufficient evidence expands the blast radius, so run deep diagnosis first and let the system replan.`}</span>
    </div>
    {operatorSkills.length > 0 && <div className="ops-skill-strip">
      <b>Skill candidate ranking · Adopted {plan?.skill_execution_chain?.mode === "serial_dependency" ? "Cross-domain serial chain" : "Single primary Skill"}</b>
      {operatorSkills.slice(0, 3).map((skill: any, index: number) => <span className={index === 0 ? "primary" : ""} key={skill.id}><strong>{index === 0 ? "Primary Skill · " : `Candidate ${index + 1} · `}{skill.name}</strong><small>{Math.round(Number(skill.confidence || 0) * 100)}% · {skill.category} · {skill.skill_type || "recovery"} · {skill.execution_authorized ? "Evidence complete, ready for approval" : asList(skill.evidence_missing).length ? `Still missing ${asList(skill.evidence_missing).join(", ")}` : "Read-only diagnosis"}</small></span>)}
      {skillChain.length > 1 && <div className="ops-skill-chain">{skillChain.map((item: any, index: number) => <span key={`${item.skill_id}-${index}`}><i>{index + 1}</i><strong>{item.skill_name}</strong><small>{item.role === "primary" ? "Run primary Skill" : `Depends on ${item.depends_on} · ${item.start_when}`}</small></span>)}</div>}
      {asList(plan?.skill_execution_chain?.ignored_secondary_skill_ids).length > 0 && <small className="ops-skill-ignored">Cross-domain dependency contract not satisfied, not loaded: {asList(plan.skill_execution_chain.ignored_secondary_skill_ids).join(", ")}</small>}
    </div>}
    {skillEvidenceStages.length > 0 && <div className="ops-skill-evidence-plan">
      <b>Progressive evidence collection</b>
      {skillEvidenceStages.map((stage: any, index: number) => <span key={`${stage.stage}-${index}`} className={stage.status}><i>{index + 1}</i><strong>{stage.stage}</strong><small>{asList(stage.evidence).map((item: any) => `${item.collected ? "✓" : "○"} ${item.label || item.id}`).join(" · ")}</small>{stage.stop_when && <em>{stage.stop_when}</em>}</span>)}
    </div>}
    {strategyDecision.selected_strategy && <div className="ops-strategy-decision">
      <b>Intelligent strategy selection</b>
      <span><strong>{strategyDecision.selected_strategy}</strong><small>Source: {strategyDecision.source || "Live evidence scoring"} · root Evidence closed: {strategyDecision.root_evidence_closed ? "Yes" : "No"}</small></span>
      {strategyDecision.guardrail && <p>{strategyDecision.guardrail}</p>}
      {strategyDecision.verified_memory?.record_id && <small>Reference verified recovery record {strategyDecision.verified_memory.record_id}; reuse the strategy only, not previous approvals or previous YAML. </small>}
    </div>}
    {hypotheses.length > 0 && <div className="ops-decision-basis">
      <b>Auditable decision basis</b>
      <small>Shows evidence, confidence, and action rationale; does not show or fabricate the model's internal chain of thought.</small>
      {hypotheses.map((hypothesis: any, index: number) => <div key={`${hypothesis.id || hypothesis.title || "hypothesis"}-${index}`}>
        <i>{index + 1}</i><span><strong>{hypothesis.hypothesis || hypothesis.title || hypothesis.root_cause || hypothesis.name || "Candidate root cause"}</strong><small>{hypothesis.reason || asList(hypothesis.supporting_evidence || hypothesis.matched_evidence).join(" · ") || "Supported by current logs, Events and resource state."}{asList(hypothesis.contradicting_evidence).length ? `; Counter-evidence: ${asList(hypothesis.contradicting_evidence).join(" · ")}` : ""}</small></span><em>{Math.round(Number(hypothesis.confidence || 0) * 100)}%</em>
      </div>)}
    </div>}
    <div className="ops-plan-columns">
      <div><b>Execution flow</b>{asList(plan.steps).map((step: any, index: number) => <div className="ops-plan-step" key={`${step.id || "step"}-${index}`}><i>{index + 1}</i><span><strong>{step.title || step.name || step}</strong><small>{step.description || step.detail || "Collect evidence and record results"}</small>{step.probe && <em>Evidence probe · {step.probe}</em>}{step.decision_rule && <small className="ops-step-decision">Decision: {step.decision_rule}</small>}</span></div>)}</div>
      <div><b>Proposed changes</b>{changes.length ? changes.map((change: any, index: number) => <div className="change-preview" key={`${change.type}-${index}`}><strong>{changeLabel(change)}</strong><span>{change.node_name ? `Node/${change.node_name}` : change.pod_name ? `Pod/${change.pod_name}` : `${change.workload_type || change.kind || "resource"}/${change.workload_name || change.name || planTarget}`}</span><code>{typeof change.command === "string" ? change.command : JSON.stringify(change.patch || change.manifest || change.value || change.storage || change.replicas || {}, null, 2)}</code>{change.skill_id && <small>Dynamic Skill: {change.skill_id}</small>}</div>) : <div className="quiet-empty">This round first collects log, event, and config evidence; it does not modify the cluster.</div>}</div>
    </div>
    {asList(plan.success_criteria).length > 0 && <div className="success-criteria"><b>Recovery criteria</b>{asList(plan.success_criteria).map((item: any) => <span key={String(item)}><CheckCircle2 size={13} />{typeof item === "string" ? item : item.description || item.name}</span>)}</div>}
    {!job && <div className="ops-approval">
      <div className="ops-approval-steps">
        <label className={classNames("ops-approval-step", reviewed && "checked")}><i>1</i><input type="checkbox" checked={reviewed} onChange={(event) => { setReviewed(event.target.checked); setError(""); }} /><span><b>Confirm target and changes</b><small>I have reviewed {planTarget}, execution steps, config diff, and recovery criteria.</small></span></label>
        {requiresHighRisk && <label className={classNames("ops-approval-step high-risk", forceApproved && "checked")}><i>2</i><input type="checkbox" checked={forceApproved} onChange={(event) => { setForceApproved(event.target.checked); setError(""); }} /><span><b>High-risk double confirmation</b><small>I understand this action may cause rolling, storage, or traffic impact; I confirm execution even at high risk.</small></span></label>}
      </div>
      {changes.length > 0 && <label className="ops-stepwise-option"><input type="checkbox" checked readOnly /><span><b>Step-by-step confirmation mode (Mandatory)</b><small>Read-only diagnosis completes automatically; every real Kubernetes write pauses before submission, showing target, diff, risk, fingerprint, and rollback method for each item; I confirm before it continues.</small></span></label>}
      {error && <div className="ops-submit-error"><AlertTriangle size={14} /><span>{error}</span></div>}
      <button className="primary ops-execute-button" onClick={execute} disabled={submitting}><ShieldCheck size={15} />{submitting ? "Submitting ops task..." : changes.length ? requiresHighRisk ? "Double-confirm and execute changes" : "Confirm change execution" : "Start deep diagnosis and replanning"}</button>
    </div>}
    {job && <OpsJobProgress job={job} onCancel={active ? cancel : undefined} />}
    {job && error && <div className="error-box">{error}</div>}
  </div>;
}
