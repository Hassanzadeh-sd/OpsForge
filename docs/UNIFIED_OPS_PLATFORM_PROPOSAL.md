# Enterprise unified ops platform proposal: establishing OpsForge as the internal SRE harness

> Purpose: technical review / project approval / persuading leadership and colleagues
> Version: OpsForge 5.3.0 · Baseline comparison: `@deepseek-ai/dsh` 0.1.0-rc.6 (deepseek-harness)

---

## 0. The one-line conclusion

**OpsForge is already a persistent, approval-gated, recovery-verifying SRE execution base (harness), and stricter than a generic coding agent's harness — the model only plans, the platform owns execution.**
It is enough as an enterprise-wide unified ops foundation; covering the full "cloud to database" stack needs no rewrite — it needs the three clear gaps closed: **the orchestration plane (multi-agent/workflows), the execution plane (controlled executors for non-K8s targets) and the infrastructure plane (multi-replica storage + OTel + multi-surface entry)**.

---

## 1. What OpsForge is now (not an "ops chat box")

OpsForge connects "detect the problem → collect evidence → diagnose the root cause → dynamically match a skill → dry-run the change → human approval → execute → verify recovery → store the lesson" into one **auditable closed loop**. Core principles:

- **The model only understands evidence, proposes hypotheses, ranks skills and proposes plans**; it never writes to clusters directly.
- **The platform owns** the action catalog, RBAC, risk gates, item-by-item human approval, execution, rollback, read-after-write and recovery verification.
- **A Kubernetes API 2xx is not recovery**: only a ready new Pod + the original error gone + `verification.recovered=true` closes the case.
- On non-recovery, keep the failure trace and continue with a differentiated strategy; never "self-report success".

Key assets already in place (all shipped in 5.x with test evidence):

| Capability | Where OpsForge lands it |
|---|---|
| Durable SRE execution | `OpsForgeDurableHarness/v3` + `ResumableSREHarness/v1`: stage checkpoints, tool/change receipts, repeated-trace stall detection and deterministic completion |
| Everything-is-a-plugin | `OpsForgePluginHarness/v1`: scoped DI, reversible effects, `observe/serial/parallel/waterfall` event types, 12 built-in plugins |
| Context compaction | `OpsForgeImportanceCompactor/v1`: prioritizes ERROR/FATAL/WARNING, securityContext and PVC/PV |
| Skill routing | Contextual Bayesian skill router: primary skill first, dependency gates, effectiveness posterior |
| Approval gates | Fail-closed waterfall gates + one-time approval credentials of `approval_id + change_fingerprint` |
| Read-after-write | Same-channel recursive field-by-field comparison + resourceVersion forward check |
| Recovery verification | Rollout + new Pods + logs/events + business criteria |
| Goal-driven continuation | Goal round driver: diagnosis → change → verification until recovery or human intervention |
| Background jobs | Owner-scoped jobs, single-flight write leases, queuing that never starves the control path |
| Model routing | Multiple OpenAI-compatible/OAuth gateways, replaceable with a deterministic engine fallback |

---

## 2. Gap analysis against the DeepSeek harness

> DSH is "a harness for a general coding agent": a whole runtime of plugins/sandboxes/approvals/sessions/goals/sub-agents/workflows/multi-surface entry. OpsForge has already implemented its **control plane (plugin kernel, events, compaction, goals, jobs, approvals, telemetry) isomorphically in Python**; the main gap is **orchestration and execution breadth**.

### 2.1 Already aligned (OpsForge has it; no rewrite needed)

Everything-is-a-plugin, scoped DI, reversible effects, four event types, append-only session events, importance compaction, the skill registry with portable packages, goal rounds, owner-scoped jobs, todo/stage checkpoints, human approval (stronger than DSH's ask-user: approval credentials bind once), change dry runs (approximating plan mode's "preview before change" semantics), telemetry (Langfuse + partial OTel), multi-model routing, the web console and an MCP server exposing K8s tools.

### 2.2 Gaps (DSH has them; OpsForge does not or only partially)

| # | DSH capability | OpsForge today | Meaning for a "unified ops platform" | Priority |
|---|---|---|---|---|
| 1 | **Sub-agent delegation and control** (spawn/fork, list/send/interrupt) | Only fixed A2A named agents (healing/incident/postmortem/observability), no generic sub-agent delegation primitives | Parallel evidence collection, cross-cluster/cross-resource parallel handling, expert sub-agent isolation | High |
| 2 | **Workflow orchestration** (script fan-out: pipeline/parallel/phases/agent) | No generic orchestration engine | Fleet-wide inspection, batch discovery, multi-target parallelism, staged orchestration | High |
| 3 | **The Ralph loop** (fresh-agent + shared persistent memory iteration) | None | The "fresh brain retry" resilience pattern for long self-healing chains | Medium |
| 4 | **A generic sandbox executor** (bash/pwsh/fs/str-replace + sandbox policy) | Deliberately keeps free shell out of the model boundary (correct), but lacks a controlled, audited, rollback-able **generic runbook/CLI executor** | Change execution for databases (psql/mysql), VMs (SSH) and cloud (CLI/SDK) | High |
| 5 | **A generic MCP client** (consuming third-party MCP tools) | Only exposes an MCP server; does not consume external MCP | Connecting existing DBA tools, ITSM and cloud CLI capabilities | Medium |
| 6 | **Plan mode as a first-class mode** | Dry run + approval exists only for "changes"; no generic "plan without executing" mode | Reviewing complex cross-resource changes | Medium |
| 7 | **A unified session/task store, searchable, with titles and export** | Job checkpoint/audit/records are persisted, but the JSON store is single-replica without unified session search | Multi-replica API, audit retention, compliance search | High |
| 8 | **OTel GenAI semantic export** | Langfuse plus partial OTel exists; GenAI semantic conventions are not exported uniformly | Unified model/tool/trace observability and cost accounting | Medium |
| 9 | **Multi-surface entry** (Web/headless/CLI/TUI) | Web + API exist; no headless/CLI/TUI | CI/CD batch runs, on-call terminals, automation integration | Medium |
| 10 | **Web search / feedback / permission preset abstraction** | Has knowledge base RAG and effectiveness stats; no live web search, per-item feedback or reusable permission presets | On-call retrieval, quality feedback loop, policy reuse | Low |

> One sentence: **the control plane is 70–80% aligned; orchestration and execution are the main gaps.** Those gaps are exactly the capabilities needed to go "from a single K8s domain to the full cloud-to-database stack".

---

## 3. Is it enough as an internal SRE harness? Verdict: yes, and stricter

**Conclusion: yes, it is enough.** The judgment is not "did we replicate every line of DSH's TypeScript" but the four essential properties of a harness:

1. **Durable execution**: recovery from process/network/host failures at deterministic checkpoints — OpsForge has the `ResumableSREHarness/v1` checkpoint + orphan job self-recovery.
2. **Model-independent completion (deterministic completion)**: the model cannot declare its own success — OpsForge's `RecoveryVerifier` only closes a case with live recovery evidence.
3. **Reversible effects + approval**: every change is rollback-able and approved item by item — OpsForge's approval credentials + rollback patch + read-after-write.
4. **Observability and learning**: traces, receipts and effectiveness are stored — OpsForge's records/effectiveness/skill metrics.

The key difference between OpsForge and a generic DSH is a **stricter risk boundary**: a generic harness hands shell/filesystem to the model as default tools, while OpsForge keeps all of that outside the model boundary and only allows it through the action catalog + approval + read-back. **This is exactly why an enterprise dares to use it on production infrastructure.**

**Boundary condition (honest statement)**: today's "enough" applies to the Kubernetes/Rancher single domain. To reach "the full cloud-to-database stack", section 2.2's execution plane must be added — otherwise it remains an excellent K8s SRE harness, not a "unified ops platform".

---

## 4. How to become the unified ops platform "from cloud to database"

### 4.1 Target architecture (three layers)

```text
Experience layer   Web console · Headless/CLI · TUI · unified search · per-item feedback
Control plane   OpsForgeDurableHarness/v3 + OpsForgePluginHarness/v1
         + Goal-driven autonomous runs · Multi-agent orchestration (sub-agents/workflows) · Unified job/session storage
Execution plane   Guarded executor (action catalog · approvals · rollback · read-back · recovery verification)
         ├─ Kubernetes/Rancher/kubeconfig (ready)
         ├─ Infrastructure adapter contract (DB / VM / middleware / storage / cloud) — adds "change execution + recovery verification"
         ├─ Controlled runbook/CLI executor (psql/mysql/ssh/cloud CLI, sandboxed + audited) — new
         └─ A generic MCP client (consuming DBA/ITSM/cloud MCP tools) — new
```

### 4.2 Unifying the execution plane (the most critical step)

Abstract the "evidence → approval → execution → read-back → verification" that currently holds only for K8s **into one contract that holds for any resource**, which every resource adapter must implement:

- Read-only discovery (discover / inventory / scan)
- Action schema (allowed actions + parameters + risk level)
- Change dry run (dry-run / explain)
- Rollback metadata (before snapshot + rollback action)
- **The resource type's "recovery criteria"** (database = connections/slow queries/primary-replica state; VM = probes/CPU/disk; cloud = instance state/quotas/billing — not just Pod Ready)

> Reuse the existing `INFRASTRUCTURE_ACTION_WEBHOOK_URL` (post-approval hand-off to DBA/cloud-management/ITSM) as a transition, and finally bring adapter change actions into the unified guarded executor's approval → execution → verification loop.

### 4.3 Completing the control plane (three things)

1. **Multi-agent orchestration**: introduce sub-agent delegation + workflow fan-out for parallel evidence collection, fleet-wide inspection and multi-cluster parallel handling.
2. **A unified persistence layer**: upgrade the single-replica JSON job store to PostgreSQL/Redis leases (or a Temporal-compatible backend), enabling multiple API replicas + audit search.
3. **Goal-driven runs + OTel GenAI**: generalize goal rounds from "incidents" to any "goal", exported uniformly as OTel GenAI semantics.

---

## 5. The phased roadmap

| Stage | Goal | Key deliverables |
|---|---|---|
| **P0 Establish the base (0–2 weeks)** | Confirm OpsForge as the internal SRE foundation | Internal images/Helm rollout, SSO/audit baseline, RBAC presets, 1–2 pilot clusters |
| **P1 Execution plane expansion (1–3 months)** | From K8s to databases/VMs/cloud | Infrastructure adapter SDK + OpenAPI, recovery criteria per resource type, a controlled runbook executor, the Aliyun RAM reference implementation |
| **P2 Orchestration and scale (2–6 months)** | Full-stack autonomous ops + multi-replica | Sub-agents/workflows, PostgreSQL/Redis leases, OTel GenAI, headless/CLI |
| **P3 Ecosystem and governance (ongoing)** | The platform as an infrastructure OS | A skill network, fault-injection baselines, offline model/skill evaluation gates, compliance reporting |

---

## 6. Risks and mitigations (an honest list)

| Risk | Description | Mitigation |
|---|---|---|
| The upstream DSH is a Developer Preview | Python SDK `0.0.0.dev0` with possible breaking changes | It does not replace the existing execution plane; the upstream is only an optional planner until a stable release + SBOM + vulnerability scanning are available |
| Single-replica storage | The current API requires replicas=1 | Do not claim multi-replica until P2 adds distributed leases/transactional storage |
| License (PolyForm Noncommercial) | Source visible, noncommercial use allowed; commercial use/packaging/redistribution needs authorization | Internal use is noncommercial; get written authorization from the maintainers before rollout to avoid compliance risk |
| Supply chain | Images/dependencies/model gateway | Domestic mirrors, hash pinning, pip-audit, SBOM, TLS |
| Model uncertainty | Model output is untrusted | Already constrained by the action catalog + approval + read-back + verification gates; the model only plans |

---

## 7. Arguments for leadership and colleagues (the value proposition)

1. **Not buying another tool, but upgrading existing assets into the platform base**: OpsForge already has the essential SRE harness capabilities; the investment closes gaps instead of rewriting.
2. **Provable reliability**: read-after-write + recovery verification + approval credentials turn "did it actually fix it" from a verbal claim into auditable evidence.
3. **Clear security boundaries**: the model only plans and the platform owns execution, naturally matching enterprise governance requirements of "human approval, rollback, traceability".
4. **Build once, reuse across the stack**: a unified resource contract + adapter pattern shares the same approval and verification machinery across K8s, databases, VMs and cloud.
5. **Continuing value**: every solved incident stores the skill and effectiveness, so the platform gets stronger with use — the compounding interest of a "base framework".
6. **Aligning with the industry**: the design mirrors the mature patterns of the Microsoft Agent Framework harness, LangGraph, Temporal and the DeepSeek harness instead of reinventing them.

---

## Appendix: accompanying review material

- Full architecture: `docs/TECHNICAL_ARCHITECTURE.md`
- Harness integration design: `docs/DEEPSEEK_HARNESS_INTEGRATION.md`
- Technical/test evidence: `docs/PROJECT_TECHNICAL_MATERIALS.md`
- Slides: `docs/ENTERPRISE_OPS_PLATFORM.pptx` (generated from this proposal)
