# OpsForge Project Technical Materials

Version: 5.3.0

Material uses: technical reviews, project reports, production delivery, and operations training

## 1. Project Positioning

OpsForge is an AI-native SRE control plane for Kubernetes, Rancher, and extended infrastructure. It is not a chatbot that only outputs suggestions; it connects the following steps into an auditable, approvable, and verifiable operations closed loop:

```text
Detect issue → collect evidence → root cause diagnosis → dynamically match Skill
        → generate change preview → step-by-step human approval → execute change
        → verify new Pod/resource state → replan if not recovered → distill experience
```

The core principles of the project are:

1. The model is responsible for understanding evidence, proposing candidate root causes, and planning recommendations.
2. The platform is responsible for the action allowlist, RBAC, risk gates, human approval, execution, and rollback.
3. The Kubernetes API accepting a change does not mean fault recovery; the new Pod status, logs, Events, and business recovery criteria must be re-read.
4. As long as clear recovery evidence has not been obtained, the failure chain stays open and differentiated plans continue to be produced.

## 2. Business and Technical Goals

### 2.1 Key Capabilities

- Onboards multiple clusters via Rancher tokens.
- Onboards Kubernetes clusters directly by uploading or pasting a kubeconfig through the web UI, with deletion support.
- SRE Run and AI Inspection reuse the same core diagnosis, Skill routing, approval, execution, and verification capabilities.
- Read ERROR, FATAL, PANIC, WARNING, and previous/current logs first, then supplement with Pod YAML, Events, Workload, PVC/PV, node, topology, and CMDB evidence as needed.
- Dynamically match a single highest-utility primary Skill; auxiliary Skills are appended serially only when explicit cross-domain dependencies and evidence gates exist.
- Supports Deployment, StatefulSet, DaemonSet, Job, CronJob, standalone Pods, and resource changes for ConfigMap, Secret, PV, PVC, Service, HPA, PDB, and more.
- All actions with side effects require step-by-step human confirmation; Shell, Pod Exec, and Node Exec likewise cannot bypass approval.
- Records every incident, plan, Skill match/selection/execution/success/failure, change receipts, and recovery evidence.
- Provides Skill success rates, resolved incident counts, and invocation lifecycle statistics, avoiding miscounting "matched" as "executed".
- Builds topology and observability context from CMDB, Prometheus, Loki, Tempo, Grafana, eBPF/Beyla, and other data.

### 2.2 Typical Fault Closed Loop

The project focused on verifying the following two types of real Kubernetes faults:

- Runtime write-permission faults: recognizes not only `permission denied` but also `unable to open database file`, read-only databases, WAL/PID/temp file creation failures, unwritable directories, and related semantics, judged together with the live securityContext, volumeMount, and Workload template.
- PVC/PV binding faults: locate the unbound PVC from Pod Pending status, Events, and YAML, then generate an approval-gated plan along the Pod → PVC → PV → StorageClass/CSI evidence chain.

Permission recovery follows a progressive strategy:

1. First try the non-root UID/GID/fsGroup alignment approach for business containers.
2. Redeploy and check the new Pod, logs, and the original fault signatures.
3. If live evidence proves the non-root approach still fails, generate a new approval object.
4. The final fallback may fully set `runAsUser=0`, `runAsGroup=0`, `fsGroup=0`, `supplementalGroups=[0]`, and `runAsNonRoot=false`, while synchronizing the container-level securityContext.
5. Recovery success is recorded only after the new Pod is Ready and the original error has disappeared.

## 3. Overall Technical Architecture

```mermaid
flowchart TD
    UI["React operations console<br/>SRE Run / Inspection / Topology / Skills / Release Governance"]
    API["FastAPI control plane<br/>task state machine / approval / audit / resource API"]
    EVIDENCE["Evidence pipeline<br/>Logs / Pod YAML / Events / Workload / PVC-PV / Node"]
    PLAN["Diagnosis and planning<br/>LangGraph SRE Flow + LLM + EvidenceRunbookEngine"]
    ROUTER["Contextual Bayesian Skill Router<br/>primary Skill first + evidence contract + effectiveness posterior"]
    GATE["Secure execution boundary<br/>action catalog / RBAC / risk gates / step-by-step human approval"]
    EXEC["Execution adapters<br/>Kubernetes / Rancher / MCP / Pod Exec / Node Exec"]
    VERIFY["Recovery verification and replanning<br/>Rollout / new Pod / Logs / Events / success criteria"]
    RECORD["Persistent records<br/>incident chains / Skill metrics / effectiveness / models / knowledge base"]
    OBS["External systems<br/>Prometheus / Loki / Tempo / Grafana / CMDB / eBPF"]

    UI --> API
    API --> EVIDENCE
    EVIDENCE --> PLAN
    PLAN --> ROUTER
    ROUTER --> GATE
    GATE --> EXEC
    EXEC --> VERIFY
    VERIFY -->|"Recovered"| RECORD
    VERIFY -->|"Not recovered"| EVIDENCE
    OBS --> EVIDENCE
    RECORD --> ROUTER
```

### 3.1 Frontend Layer

- Tech stack: React 19, TypeScript, Vite.
- Ops tasks poll the backend for real state and never fake step progress in the browser.
- The four-phase progress is fixed as: collect evidence, root cause diagnosis, submit change, recovery verification.
- Displays change targets, YAML Patch/Manifest, Shell commands, risks, and rollback methods item by item.
- The backend continues execution only after the user checks and submits one-time approval credentials bound to the action fingerprint.
- 2D topology uses React Flow/Dagre; 3D topology uses Three.js.

### 3.2 Control Plane API

- Tech stack: Python, FastAPI, Pydantic, Uvicorn, httpx.
- Provides cluster onboarding, the resource catalog, SRE Run, AI Inspection, ops tasks, approvals, Skills, model configuration, Knowledge Base, release governance, topology, and observability interfaces.
- Ops tasks string multiple rounds of plans together with the same incident lineage, saving attempted actions, Skills, change fingerprints, and failed verification results.
- API replicas are currently required to stay at 1; before distributed execution leases are introduced, the in-process coroutine mapping is not declared multi-replica safe.

### 3.3 Agent and Planning Layer

- `agents/sre_graph.py`: the SRE Run diagnostic graph and model degradation logic.
- `agents/remediation_engine.py`: EvidenceRunbookEngine, which produces candidate root causes, forensics steps, actions, and recovery criteria from Kubernetes evidence.
- `backend/app/services/ops_skill_registry.py`: Skill package loading, joint semantic/evidence/historical-effectiveness scoring, and lifecycle statistics.
- `backend/app/services/ops_skill_runtime.py`: materializes the selected built-in executable Skills into concrete changes.
- `backend/app/services/ops_execution.py`: bounded asynchronous execution primitives with heartbeat, cancellation, and hard timeouts.
- `agents/effectiveness.py`: records models, Skills, plans, and final recovery outcomes.

### 3.4 Cluster and Infrastructure Access Layer

- Rancher: accesses downstream Kubernetes APIs via URL, Bearer Token, and cluster ID.
- kubeconfig: stored encrypted in the SQLite registry, supporting connection probes, resource reads, token refresh, and cluster deletion.
- Kubernetes Python Client: reads objects, logs, and Events, and executes structured resource changes.
- MCP: provides a standardized Kubernetes operations tool interface.
- Node Exec: enters nodes via a restricted DaemonSet/execution container, still constrained by the action catalog and human approval.
- Cloud/Infrastructure Adapter: provides a unified extension contract for databases, virtual machines, storage, middleware, and cloud resources.

## 4. Core Intelligent Operations Workflow

### 4.1 Evidence Priority

Evidence is collected progressively by cost and diagnostic value:

1. Target Pod status, current logs, previous logs.
2. ERROR/FATAL/PANIC/WARNING and semantic fatal error summaries.
3. Workload template, container status, lastState, securityContext, volumeMount.
4. Events, PVC/PV, StorageClass/CSI, and node status.
5. Service/Endpoint, recent changes, and release information.
6. Escalate to CMDB, dependency topology, metrics, tracing, and eBPF traffic only when local evidence cannot close the loop.

CMDB or optional observability system failures do not block remediation already proven by local Kubernetes evidence.

### 4.2 Division of Labor Between the LLM and the Deterministic Engine

The LLM receives real evidence, the action catalog, matched Skill summaries, historical failure fingerprints, and the previous round's recovery verification result, and returns structured JSON:

- Multiple candidate root causes with confidence scores;
- Supports evidence and counter-evidence;
- Discriminative evidence still to be collected;
- The primary Skill, optional auxiliary Skills, and dependency gates;
- One candidate action with its rationale.

Model output cannot be executed directly. The platform then performs:

1. JSON structure validation.
2. Action catalog validation.
3. Target and parameter completion.
4. Risk level and rollback strategy injection.
5. Deduplication of failed action/parameter fingerprints.
6. Skill evidence contract and allowed action validation.
7. Human approval.

When the model is unavailable or times out, EvidenceRunbookEngine continues to provide deterministic candidates; if neither the model nor the deterministic path can prove a safe change, the system explicitly ends the current diagnosis round and preserves the evidence gap instead of pretending success.

### 4.3 Skill Routing Algorithm

The Skill Router ranks candidates with contextual Bayesian utility, combining:

- Model candidate root cause priors;
- Current evidence coverage;
- Symptom and semantic relevance;
- The Beta posterior of Skill historical successes/failures;
- Penalties for Skills/actions already failed in the current failure chain;
- Change risks;
- Evidence uncertainty.

Execution rules:

- Only the highest-utility primary Skill executes at any given moment.
- When confidence or evidence is insufficient, execute only the Skill's read-only forensics steps and re-rank after supplementing evidence.
- The generic CrashLoop Skill only performs triage; it must not own write actions, nor become the incident terminal state.
- Auxiliary Skills are enabled serially only when the model provides explicit cross-domain dependencies, reasons, and gate evidence.
- "Matched, selected, planned, approval requested, executed, succeeded, failed, rolled back" are counted separately.

### 4.4 Anti-Hang State Machine

5.0.0 splits root cause diagnosis into independently observable phases:

```text
root_cause_diagnosing
  → llm_planning
  → llm_planning_done / llm_planning_failed
  → skill_router_processing
  → skill_router_done / skill_router_timeout / skill_router_failed
  → root_cause_diagnosed
  → diagnosis_done
```

Key engineering measures:

- The LLM is invoked in a thread and bounded by an independent hard timeout.
- The Skill Router's synchronous registry and metrics storage also run in an independent thread with a default 18-second hard timeout.
- Deterministic replanning without the LLM defaults to a 20-second hard timeout.
- The outer root cause diagnosis budget must cover at least the LLM, the Router, and wrap-up time.
- Persisting progress itself waits at most 1 second and must never block remediation in reverse.
- Abnormal exits of background coroutines must write a terminal state.
- When a query finds "task still running but the execution coroutine is lost", old approvals are automatically revoked and recovery restarts from live evidence.
- The frontend no longer misrenders missing timing fields as "0 seconds elapsed, 0 seconds remaining".

## 5. Security and Approval Design

### 5.1 Boundaries the Model Must Not Cross

- Only actions registered in the action catalog are allowed.
- Namespace and resource scopes are constrained by RBAC, the Allowlist, and target discovery.
- All Kubernetes write operations, Shell, Pod Exec, and Node Exec require per-item human approval.
- Each approval is bound to `approval_id + change_fingerprint + change_index` and consumed once.
- When new evidence changes the actions, old approvals are automatically invalidated.
- API/RBAC/certificate/network execution channel failures are never misjudged as business recovery.
- Logs, audits, and API responses apply unified sensitive-field redaction.

### 5.2 Rollback and Verification

- Every action must carry rollback instructions; supported actions may include structured rollback patches.
- After the change, wait for the rollout and re-locate the replacement Pod.
- Verifies Ready status, restart counts, termination reasons, log errors, Events, and the original success criteria.
- Incident status can enter `completed` only when `verification.recovered=true`.
- When not recovered, save `_last_failure` and the action fingerprint; rewriting only the rationale and repeating the same ineffective plan is forbidden.

### 5.3 SRE Implementation of Canary Releases

5.0.0 upgrades the original "display the canary strategy and patch the Deployment in one shot" into a real Argo Rollouts canary:

1. The existing BFS dependency graph algorithm computes the failure domain, reachable nodes, critical dependencies, and blast radius.
2. The release risk algorithm selects the initial canary percentage, growth step, maximum percentage, and observation window based on the error budget, recent anomalies, dependency impact scope, and the change channel.
3. The replica discretization algorithm computes the true minimum weight per Pod; if it exceeds the approved cap, it blocks instead of implicitly expanding the blast radius.
4. Argo runs an AnalysisRun after each `setWeight` and calls back to OpsForge in real time to query SLO status and the Prometheus error rate/P99.
5. Missing metrics are inconclusive; hard threshold violations are failed; neither may continue to expand.
6. Pause indefinitely after reaching the algorithm's cap; a second operator approval is required for `promoteFull`.
7. On failure, restore the stableRS first, then restore the source Deployment template from that ReplicaSet; the rollback chain closes only when both the runtime state and the declared state are restored.

This design embodies SRE error budget gates, progressive delivery, minimal blast radius, automatic fallback, human approval for high risk, and verifiable recovery, rather than just a Kubernetes RollingUpdate.

### 5.4 Recovery and Compliance Layering for Permission Faults

`runAsUser/runAsGroup/fsGroup=0` is a business recovery measure, not a long-term security baseline. Permission Skills execute within the following boundaries:

1. First prove that the error path, volumeMount, runtime UID/GID, and ERROR/WARNING logs belong to the same failure chain; application-wrapped errors such as database open failures alone cannot directly authorize root.
2. Prefer the image-declared business UID/GID, `fsGroup`, `supplementalGroups`, or storage-side ownership/ACL so the container keeps running as non-root.
3. The full root patch is presented only after the complete non-root plan has actually been rolled out and the new Pod still reports the same error; this step requires fresh human approval and must not reuse the previous stage's approval.
4. The root plan keeps `allowPrivilegeEscalation=false`, saves a pre-change snapshot, and is limited to a single Workload; after success, residual risk is recorded and a separately proposed rollback-capable non-root hardening plan follows.
5. If it still fails after going root, repeating identical patches is forbidden; the system turns to `readOnly`, NFS `root_squash`, CSI permissions, capacity, I/O, database corruption, or backend directory ACLs, and explicitly requires the corresponding storage administrator to handle it.

When extending to full-cluster risk, no "uniformly switch to root" automation rule is used. OOM, probes, images, ConfigMap/Secret, PVC/PV, networking, node pressure, and release failures are each owned by the Skill whose evidence matches best; every Skill is constrained by target scope, blast radius, the action allowlist, per-item approval, rollback, and recovery criteria. Risks found by scanning only create pending incidents and never automatically gain write permissions.

## 6. Data and Persistence

| Data | Default production path | Purpose |
|---|---|---|
| Cluster registry | `/var/lib/opsforge/clusters.db` | encrypted kubeconfigs, connection states |
| Ops tasks | `/var/lib/opsforge/ops-jobs.json` | incident chains, events, plans, approval states |
| Skills | `/var/lib/opsforge/ops-skills/` | standard Skill packages and reference materials |
| Skill metrics | `_usage.json` in the Skill root directory | lifecycle counts and incident resolution rate |
| Ops effectiveness | `/var/lib/opsforge/effectiveness-state.json` | model/Skill/plan recovery outcomes |
| Reliability state | `/var/lib/opsforge/reliability-state.json` | SLOs, error budgets, release governance |
| Model configuration | `/var/lib/opsforge/model-profiles.json` | multi-model Profiles and routing |
| Knowledge Base | `/var/lib/opsforge/knowledge-base.json` | uploaded materials and operations knowledge |

Production deployment requires mounting `/var/lib/opsforge` to a writable PVC. Cluster credentials, model keys, Rancher tokens, and encryption keys should use Kubernetes Secrets and must not be written into ConfigMaps or the code repository.

## 7. Engineering Implementation

### 7.1 Primary Tech Stack

| Layer | Technology |
|---|---|
| Web | React 19、TypeScript、Vite、React Flow、Dagre、Three.js |
| API | Python 3.11+、FastAPI、Pydantic、Uvicorn、httpx |
| Agent/LLM | LangGraph、LangChain、OpenAI-compatible API、OAuth Client Credentials |
| Kubernetes | Kubernetes Python Client、kubectl、Rancher API、MCP |
| Data | SQLite, atomic JSON files, Fernet encryption |
| Observability | Prometheus, Loki, Tempo, Grafana, Langfuse, eBPF/Beyla |
| Delivery | Docker multi-stage build, Docker Compose, Helm, Kubernetes YAML |
| Testing | pytest/unittest, real Kind/K3s, httpx, kubectl, TypeScript Compiler, Vite |

### 7.2 Code Structure

```text
agents/                  SRE graph, LLM clients, remediation engine, effectiveness records
backend/app/             control plane API, state machines, schemas, domain models, and services
backend/app/services/    cluster registration, Skill, evidence, execution, resource, and reliability services
mcp_servers/             Kubernetes MCP Server
cmdb/                    local CMDB and topology services
cloud/                   infrastructure adapter interfaces
frontend/modern/         React operations console
charts/opsforge/         production Helm Chart
manifests/               native Kubernetes deployment manifests
scripts/                 build, image sync, and Linux/Windows deployment tools
tests/                   unit, state machine, and real Kubernetes E2E
```

### 7.3 Images and Runtime Shape

- The main image uses a Docker multi-stage build: the Node stage compiles the frontend, and the Python stage installs hash-pinned dependencies and packages the backend with all Agents.
- The default runtime user is non-root `10001:10001`.
- Production Helm/YAML can start API, observability, Healing, Incident, Postmortem, Adapter, and MCP containers within a single Pod, sharing runtime storage.
- Node Exec uses a separate image and its own controlled permission boundary.
- China-region networks can complete builds and pulls via registry mirrors and custom npm/PyPI/Debian sources.

## 8. Verification Evidence for This Release

5.3.0 completed:

- Full Python test suite: 229 passed + 25 subtests (including a unified execution contract matrix for 11 common Kubernetes executable Skills); the standard-library unittest gate is 229 tests.
- Frontend production build: TypeScript checks and the Vite build pass.
- New `ResumableSREHarness/v1`: phase checkpoints, tool/change receipts, repeated-trajectory stall detection, and deterministic completion determination are all persisted with the OpsJob; the model cannot mark a task as recovered on its own.
- The HTTP concurrency gate now queues instead of returning "operations overload" after 1.5 seconds; task creation, status reads, per-item approvals, and interruptions belong to the priority control path and are never starved by dashboard or slow list requests.
- Both Beyla and Alloy are scheduled for full coverage across compatible Linux nodes and tolerate all taints; Alloy writes cluster/node Loki labels, and the topology page shows collector coverage and real flow nodes for the current window separately, so missing nodes can be located directly; when Loki has no data, a time-limited read-only log fallback runs for each collector Pod via Rancher/kubeconfig, so forwarding-chain failures are no longer misreported as "no eBPF".
- Common Kubernetes faults have been upgraded from "Skill name matching" to 12 versioned server-side executors: volume/SQLite write permissions, PVC/PV, OOM, probe slow start, image auth and architecture, ConfigMap references, Service/Endpoint, release regression, node pressure, PDB deadlock, CPU capacity, and DNS/CNI; scheduling/quota/admission and certificate/Webhook use separate high-risk Skills that only diagnose and never fabricate changes without approved target values, Secrets, or PKI artifacts.
- Ops concurrency is now based on actual Kubernetes write leases: evidence collection and human approval waits do not occupy execution slots, tasks beyond the global write cap are queued, and the same resource stays single-flight, eliminating the legacy "automated operations concurrency reached the protection threshold" caused by pending approval tasks.
- The 3D topology adds default auto-orbit, pause/resume controls, real-time status indicators, and a dark starfield backdrop; a local simulation with 6 nodes and 6 relationship edges verified Three.js rendering and continuous rotation, with no warning/error in the browser console.
- Ops effectiveness shows by default only resolved issues with `verification.recovered=true`; the summary directly displays the issue count, recovered Workloads, and recovered Pods.
- A single record can be expanded to show root causes, matched Skills, the final strategy, post-approval changes, differentiated rerouting history, and recovery verification evidence; failures and read-only diagnoses are no longer mixed into the effectiveness list.
- Real DeepSeek path: completed `llm_planning → llm_planning_done → skill_router_processing → skill_router_done` in 11.32 seconds, with model source `llm+EvidenceRunbookEngine`.
- Skill Router hang simulation: after the LLM returns, the Router is artificially blocked; the task produces `skill_router_timeout` within an independent hard timeout and returns safely.
- Orphan task simulation: when run state exists but the execution coroutine is lost, a query triggers recovery from fresh evidence and revokes old approvals.
- Real Kind Kubernetes permission fault closed loops (three scenarios: SQLite file open failure, mkdir permission denied, and GID mismatch):
  - Create CrashLoop Pods where a non-root securityContext causes file and SQLite database creation failures;
  - The product collects real Kubernetes evidence through public APIs;
  - Dynamically match the permission recovery Skill;
  - Two independent human approvals;
  - After the first non-root plan fails verification, automatically escalate to a separately approved full root plan;
  - Once a stage has been accepted by the API, it is recorded immediately, and identical patches are no longer resubmitted due to same-process replanning;
  - Actually patch the Deployment and roll out new Pods;
  - After old Pods are deleted by the ReplicaSet, new Pods are automatically re-located by Workload owner, Pod lineage is recorded, and log collection continues;
  - Recovery verification judges only the latest controller revision; old CrashLoop Pods no longer permanently veto a converged new ReplicaSet;
  - After the new Pod is Ready, use bounded Pod/log/Workload evidence instead of re-running the full slow deep forensics;
  - New Pod Ready, original error gone, finally `completed/recovered=true`;
  - When root still fails, do not repeat the patch; switch to read-only volumes, NFS `root_squash`, CSI, capacity, or the explicit administrator boundary of the storage backend.
- kubeconfig decoupled from the Rancher loop: real K3s clusters are onboarded encrypted via `/api/clusters`, fully executing LLM diagnosis, Skill matching, two approvals, the Deployment patch, rolling updates, and recovery verification.
- Dual-entry onboarding compatibility: the page can choose Rancher URL/Token or kubeconfig; existing ConfigMap/Secret Rancher configurations remain in default effect when only the image is replaced, a page-provided new configuration overwrites them encrypted only after successful validation, and removing the override automatically falls back.
- Status-aware log evidence: when a container has not started, the Kubernetes log HTTP 400 is no longer treated as the end point; the waiting reason/message is retained, and current/previous logs of the anomalous Pod with the highest evidence priority are supplemented within the Workload scope.
- eBPF/Beyla topology: compatible with both `namespace/pod/container` and `namespace_name/pod_name/container_name` labels and with plain-text and JSON-wrapped flow logs; still merges real observed edges when CMDB is degraded.
- Information architecture: core entries are consolidated into SRE Run, AI Inspection, Topology Impact, and the Skill library; operations overview, resource events, and ops effectiveness are grouped under Platform Capabilities.

## 9. Tools Used During the Project

### 9.1 Requirements and Design

- PowerPoint: serves as the baseline for the original business goals, page effects, and functional closed loops.
- Mermaid: documenting the control plane, evidence flow, approval, and recovery verification architecture.
- Codex: codebase analysis, cross-module implementation, test orchestration, issue localization, and technical documentation organization.

### 9.2 Development and Debugging

- Git, GitHub: version control, history redaction, releases, and public repository delivery.
- ripgrep: locating call chains, environment variables, images, and sensitive fields across repositories.
- Python, pytest/unittest: backend, algorithm, state machine, and exception branch testing.
- npm, TypeScript Compiler, Vite: frontend type checking and production builds.
- Docker: multi-stage image builds, runtime environments, and offline image verification.
- Kubernetes/kubectl and K3s: real Workload fault injection, patching, rollouts, and recovery proof.
- httpx/curl: API, model gateway, and health checks.
- DeepSeek OpenAI-compatible API: real structured root cause planning and Skill routing input validation.

### 9.3 Production and Delivery

- Helm and native YAML: cluster deployment and configuration overrides.
- Docker Registry/GHCR and China-region mirrors: public image publishing and company private registry synchronization.
- Kubernetes Secret: model credentials, Rancher tokens, cluster encryption keys, and third-party credentials.
- Prometheus, Loki, Tempo, Grafana, Langfuse: metrics, logs, tracing, and model call observability.

## 10. Materials for Reports or Defenses

It is recommended to organize the report in the following order:

1. A one-page project background: why traditional alerting, chat suggestions, and script automation cannot prove recovery.
2. A one-page goals summary: onboardable, diagnosable, approvable, executable, verifiable, and knowledge-retentive.
3. A one-page overall technical architecture diagram.
4. A one-page AgenticOps state machine and security boundaries.
5. A one-page evidence priority and intelligent root cause diagnosis.
6. A one-page Skill dynamic routing algorithm and the one-primary-multi-auxiliary rules.
7. A one-page permission fault case: logs → YAML → Skill → two approvals → Deployment patch → new Pod recovery.
8. A one-page PVC/PV case: Pending/Event → PVC → PV/StorageClass/CSI → change and verification.
9. A one-page records and metrics summary: incident lineage, Skill lifecycle, success rate, and resolved count.
10. A one-page engineering implementation: tech stack, code structure, images, and deployment topology.
11. A one-page security design: RBAC, Secrets, the action catalog, approval fingerprints, and rollback.
12. A one-page test results summary with real Kubernetes evidence.
13. A one-page production deployment and future evolution roadmap.

### 10.1 Recommended Demo Script

1. Open a Deployment that is CrashLooping due to a securityContext mismatch.
2. Initiate deep analysis from an SRE Run or an Inspection.
3. Present ERROR/WARNING logs, Pod YAML, Workload, and storage evidence.
4. Show that the LLM has returned, that the Skill Router has completed, and the primary Skill.
5. Review the first-round non-root patch and grant human approval.
6. Show that the new Pod still fails; the platform does not claim success.
7. Present the differentiated root fallback patch and perform a second independent approval.
8. Show the Deployment's real generation/ReplicaSet changes.
9. Show the new Pod Ready, success logs, and `verification.recovered=true`.
10. Open the Records/Skills page to view the same incident chain and Skill effectiveness statistics.

## 11. Recommendations for Future Evolution

- Support multi-replica API execution only after introducing distributed task leases and queues.
- Gradually migrate JSON state to a transactional database while keeping exportable Skill packages.
- Add more executable Skills verified by real E2E tests for different CSIs, databases, virtual machines, and middleware.
- Add offline model/Skill evaluation and release gates based on incident replay sets.
- Run continuous consistency checks across eBPF traffic, Service/Endpoint, and CMDB relationships.
- Establish policy approvals for high-risk root fallbacks, tiered by namespace, image, and business criticality.
