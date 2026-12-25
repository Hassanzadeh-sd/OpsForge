# OpsForge × Official DeepSeek Harness Adaptation Design

Last updated: 2026-08-14

Official baseline: [`deepseek-ai/deepseek-harness`](https://github.com/deepseek-ai/deepseek-harness), audited commit `47f943859bef60e4160492346772ded9b24f765a`.

## Conclusion

OpsForge is not being wholly rewritten as the official TypeScript/Node runtime. The approach is "isomorphic plugin kernel + optional upstream planning adapter + native production execution plane":

1. Land the official Harness designs — plugins, scoped services, event patterns, reversible Effects, Session Events, Profile/Bundle/Patch, context compaction, Goal/Job, and more — into OpsForge.
2. DeepSeek or any OpenAI-compatible model continues to handle root cause hypotheses, Skill ranking, and structured remediation plans.
3. Kubernetes forensics, human approval, action validation, Rancher/kubeconfig execution, write-back verification, and continuous recovery verification remain under OpsForge control.
4. The official Node/TypeScript `@deepseek-ai/dsh` may later be enabled as an out-of-process Planner without write permissions, but it must never become the Kubernetes mutation authority.

Reason: the official repository is currently explicitly labeled Developer Preview, the audited version is `0.1.0-rc.5`, and breaking changes may occur in the future. The official dynamic Cordis package's `node:vm` only isolates global variables, and the official documentation explicitly states that it is not a security boundary and should be treated like Bash. Directly replacing the production AIOps control plane would amplify supply chain, compatibility, and execution permission risks.

## Production Architecture

```mermaid
flowchart LR
  UI["OpsForge UI\nSRE Run / AI Inspection"] --> API["Ops API"]
  API --> H["OpsForgePluginHarness/v1"]
  PROFILE["Profile → Bundle → Patch"] --> H
  PKG["Mounted out-of-tree packages"] --> PROFILE

  subgraph PLUGINS["Everything is a Plugin"]
    EVT["Typed Session Events"]
    CMP["Importance Compactor"]
    PLAN["DeepSeek Planner"]
    SKILL["Evidence Skill Router"]
    G1["Approval Waterfall Guard"]
    G2["Execution Target Guard"]
    EXEC["Kubernetes Executor"]
    RAW["Read-after-write Verifier"]
    REC["Recovery Verifier"]
    GOAL["Goal Round Driver"]
    JOB["Owner-scoped Jobs"]
  end

  H --> EVT --> CMP --> PLAN --> SKILL --> G1 --> G2 --> EXEC --> RAW --> REC --> GOAL --> JOB
  EVT --> STORE["Hash-chained JSONL\nReplay / Fork / Resume"]
  PLAN -. "optional planner only" .-> DSH["Official DeepSeek Harness\nNode runtime / isolated gateway"]
  EXEC --> R["Rancher API"]
  EXEC --> K["Encrypted kubeconfig"]
  R --> C["Kubernetes API"]
  K --> C
```

## Capability Mapping

| Official Harness Capability | OpsForge Landing Point | Real Constraint |
|---|---|---|
| Everything is a Plugin | `HarnessPluginRuntime`, built-in common/domain/Domain Agent plugins, and external packages in mount directories | external packages require no core changes; they become `pending_dependencies` when dependencies are unmet |
| Profile / Bundle / Patch | ordered composition by `HarnessPackageManager` with Provider priority overrides | online Profile switching is locked by default and audited throughout |
| Cordis Service / Inject | scoped service registration with nearest-scope override | `job:*` and `cluster:*` take priority, falling back to global when absent |
| Emit / Serial / Parallel / Waterfall | four types of typed event dispatch | conflicting registrations on the same event pattern are rejected |
| Reversible Effects | plugin unloading reclaims services, listeners, and Effects in LIFO order | Consumers automatically revert to pending after a Provider is removed |
| Append-only Session Event | `HarnessEventStore` JSONL fact stream + OpsJob fast projection | persistence across restarts, hash chaining, redaction, replay/fork/resume/child drill-down |
| Plugin Permission | external packages request/grant/deny permissions with signature digests | external packages can never obtain K8s mutation, Ops execute, or Secret read |
| Tool Guard / Approval | the `tools/pre-execute` waterfall gate | fails closed without a current human approval receipt and sends no Kubernetes requests |
| Context Compaction | `OpsForgeImportanceCompactor/v1` | prioritizes retaining ERROR/FATAL/WARNING, Pod status, securityContext, PVC/PV, and recent failures |
| Skill Registry | the existing dynamic Skill Registry + executable handlers | only one highest-match Skill is selected by default; multiple Skills require explicit dependencies and gated evidence |
| Goal Round | persistent failure chains continue diagnosis → change → verification | the case closes only when live recovery criteria pass; on failure, strategies keep rotating |
| Jobs | target single-flight, queuing, and owner/job states | waiting for human approval does not occupy an execution concurrency slot |
| LLM Adapter | the existing OAuth/OpenAI-compatible DeepSeek client | the model can only propose plans and cannot write to the cluster directly |
| Telemetry | Langfuse, tool receipts, Skill Records, effectiveness records | secrets, tokens, and kubeconfigs never enter events or model context |
| Callable Service Provider | the composition root binds the Planner, Skill Router, K8s Executor, write-back verification, recovery verification, and the Agent Loop to stable service names | built-in high-privilege Providers are callable only inside the Harness, and external service APIs do not expose the mutation authority |
| Plugin authoring | frontend forms/the model draft the Manifest, then download the complete Provider + Skill + tests + Docker/K8s project | the generated project is read-only by default and explicitly `implemented: false`; acceptance is only possible after the team integrates the real vendor API |

## Integrated Plugins

- `opsforge.session-events`
- `opsforge.context-compaction`
- `opsforge.deepseek-planner`
- `opsforge.skill-router`
- `opsforge.approval-gate`
- `opsforge.execution-target-guard`
- `opsforge.kubernetes-executor`
- `opsforge.read-after-write`
- `opsforge.recovery-verifier`
- `opsforge.goal-round-driver`
- `opsforge.owner-scoped-jobs`
- `opsforge.telemetry`
- `opsforge.agent-trace`
- `opsforge.agent-loop`
- `opsforge.agent-orchestrator`
- `opsforge.agent.kubernetes`
- `opsforge.agent.database`
- `opsforge.agent.virtual-machine`
- `opsforge.agent.storage`
- `opsforge.agent.middleware`
- `opsforge.agent.cloud`
- `opsforge.agent.network`

`GET /api/ops/capabilities` returns each plugin's status, dependencies, services, events, Profiles, permissions, callable Providers, and upstream runtime readiness. The frontend "Platform Capabilities → Plugin Hub" displays plugins/Profiles, the service dependency graph, team onboarding, session events, branch recovery, and permission auditing, and supports validation, importing declarative plugins, and downloading the complete team plugin project. For the full comparison see [DEEPSEEK_HARNESS_PARITY_MATRIX.md](./DEEPSEEK_HARNESS_PARITY_MATRIX.md), for external plugin development see [HARNESS_PLUGIN_DEVELOPMENT.md](./HARNESS_PLUGIN_DEVELOPMENT.md), and for database/VM/storage team onboarding see [PLUGIN_TEAM_ONBOARDING.md](./PLUGIN_TEAM_ONBOARDING.md).

## Security Boundaries

A write operation must pass through, in order:

```text
Live evidence → primary Skill → structured actions → per-item human approval
→ Approval Guard → Target Guard → Kubernetes API
→ write-back verification on the same channel → new Pod/business recovery verification → close the case or start the next round
```

Even if enabled later, the official Harness may only return JSON planning results. The following capabilities must never be mounted into the production Planner:

- Local Bash, PTY, subprocess;
- Raw filesystem editors;
- `danger-full-access` sandbox；
- Tools that can directly access kubeconfigs, Rancher tokens, or Kubernetes ServiceAccount tokens;
- Any mutation tool that bypasses the OpsForge ApprovalGate.

## Upstream Runtime Enablement Conditions

By default, the official dsh runtime is neither installed nor started. It can be adopted as an optional Planner only when all of the following conditions are met:

1. The official project ends Developer Preview and ships a version with a stable compatibility commitment;
2. Pin versions and artifact hashes, and complete amd64/arm64, SBOM, license, and vulnerability scans;
3. Use a Cordis configuration with no Bash, no FS, no subprocess, and no dynamic code execution;
4. Regression passes for the internal OAuth/OpenAI-compatible gateway, TLS, and structured JSON;
5. Faults or timeouts automatically fall back to the existing `GatewayChatModel` and never stall root cause diagnosis;
6. Upstream Agent output must still pass through OpsForge Skill/action normalization and human approval.

Environment probes:

```text
DEEPSEEK_HARNESS_UPSTREAM_ENABLED=false
DEEPSEEK_HARNESS_CORDIS_CONFIG=
DEEPSEEK_HARNESS_GATEWAY_URL=
```

Even if the first variable is mistakenly set to `true`, the upstream runtime is not marked ready without an audited Planner-only Cordis configuration.

## Criteria for Future Full Replacement

Only when the official framework simultaneously achieves stable releases, enterprise gateway support, tool-free Planner configuration, process-level resource isolation, and a fully passing closed-loop E2E will replacing the "planning loop" with the official JSON-RPC Agent be considered. Kubernetes changes and recovery verification still do not migrate out of the OpsForge execution plane.
