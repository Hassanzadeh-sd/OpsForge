# OpsForge technical architecture and extensible design

> OpsForge (Cloud Infrastructure Site Reliability Engine) is an intelligent reliability control plane for Kubernetes, cloud resources, databases, VMs, middleware and storage. The model understands evidence, proposes hypotheses and dynamically selects skills; the deterministic harness owns state, permissions, approvals, execution, read-back and recovery judgment.

## Overall architecture diagram

```mermaid
flowchart TB
  subgraph UX["Experience layer · OpsForge console"]
    CHAT["SRE Run"]
    INSPECT["AI Inspection"]
    TOPO["3D topology / blast radius"]
    SKILLS["Skill library / effectiveness records"]
    PLATFORM["Platform capabilities / full-stack resources"]
  end

  subgraph CP["Control plane · FastAPI"]
    API["Unified API / SSE / health"]
    ROUTER["Contextual Bayesian Skill Router"]
    PLANNER["DeepSeek Root-Cause Planner"]
    MEMORY["Skill memory / RAG / effectiveness learning"]
    TOPOLOGY["CMDB + eBPF topology algorithms"]
  end

  subgraph HARNESS["OpsForgeDurableHarness/v3 + OpsForgePluginHarness/v1"]
    E["1 Fresh evidence contract"] --> H["2 Multi-hypothesis diagnosis"]
    H --> S["3 Single primary skill / combined when needed"]
    S --> G["4 Risk and blast-radius gate"]
    G --> A["5 Human approval checkpoint"]
    A --> X["6 Idempotent execution"]
    X --> R["7 Same-channel read-after-write"]
    R --> V["8 Rollout + Pod + business verification"]
    V -->|"Recovered"| DONE["Closed loop / records / skill effectiveness"]
    V -->|"Not recovered"| H
  end

  subgraph TRANSPORT["Execution and observation transport"]
    RANCHER["Rancher Proxy"]
    KCFG["Encrypted kubeconfig"]
    MCP["Kubernetes MCP"]
    INFRA["Infrastructure adapter contract"]
  end

  subgraph TARGETS["Managed resources"]
    K8S["Kubernetes / Argo Rollouts"]
    ALI["Alibaba Cloud ECS/ACK/RDS/PolarDB/SLS/ARMS..."]
    DOMESTIC["Huawei Cloud / Tencent Cloud / domestic databases"]
    DC["VM / middleware / domestic storage / private cloud"]
  end

  subgraph EVIDENCE["Evidence and state"]
    OBS["Prometheus / Loki / Tempo / Alloy / eBPF"]
    CMDB["CMDB / Service / EndpointSlice / Events"]
    STORE["Job Checkpoint / Audit / Records / Knowledge"]
  end

  UX --> API
  API --> CP
  ROUTER --> HARNESS
  PLANNER --> HARNESS
  MEMORY <--> HARNESS
  TOPOLOGY --> HARNESS
  HARNESS <--> STORE
  HARNESS --> TRANSPORT
  RANCHER --> K8S
  KCFG --> K8S
  MCP --> K8S
  INFRA --> ALI
  INFRA --> DOMESTIC
  INFRA --> DC
  TARGETS --> OBS
  TARGETS --> CMDB
  OBS --> E
  CMDB --> E
```

## Why real changes can now be proven

In the past, a Kubernetes API 2xx produced a `completed` receipt. That only proves the API accepted the request — not that it wrote to the right cluster and Deployment, nor that the patched fields truly persisted.

Every workload change today follows this transactional evidence chain:

1. Read the target object through the same transport that will execute the change, recording UID, resourceVersion and generation.
2. Freeze the complete patch approved this round; timestamps and default fields are generated once so execution and verification use the same payload.
3. Choose Rancher, encrypted kubeconfig or local MCP execution based on the target cluster type.
4. After the API returns, re-read the same UID through the same channel.
5. Recursively compare the approved patch field by field and verify resourceVersion moved forward.
6. When the post-write condition fails, the round is marked failed and never enters the false "submitted successfully" loop.
7. Then wait for the controller observedGeneration, the rollout, new Pod readiness, logs/Events and stable business probes.

The mechanism is also idempotent: if the live object already equals the approved patch, it records `already_applied` without rolling the workload again.

## Harness technology fusion

OpsForge did not transplant the shell autonomy of a generic coding agent into production clusters; it absorbed the mature runtime capabilities and rewrote them with SRE risk boundaries:

| Cutting-edge capability | Where OpsForge lands it | SRE constraints |
|---|---|---|
| Durable jobs / todo / mode | `OpsForgeDurableHarness/v3` stage contracts, typed events, todos, checkpoints and resume tokens | Progress only along evidence → root cause → change → verification |
| Everything is a plugin | The scoped services, four event types, reversible effects, external packages and dependency activation of `OpsForgePluginHarness/v1` | Planner, skills, approvals, execution, read-back and verification are all replaceable without bypassing the gates |
| Profile / Bundle / Patch | Ordered composition, config overrides and provider switching via `HarnessPackageManager` | Production online switching is off by default; once enabled every operation enters the audit stream |
| Service definitions | Plugins explicitly declare provides/requires, version constraints, scope and permissions | Missing dependencies or permissions fail closed; no degraded activation |
| DeepSeek harness compatibility | Architecture-isomorphic plugin layer; the upstream Python SDK/JSON-RPC is reserved as an optional planner only | The upstream runtime holds no Kubernetes write permissions; the Developer Preview does not replace the existing execution plane |
| Tool loop | Dynamic skills and the controlled action catalog | The model cannot invent unregistered actions |
| Human interrupt/resume | Approval checkpoints, the approval ledger and execution slots released while waiting | Every change needs personal confirmation by default |
| Durable execution | Job store fast projection + JSONL append-only events, hash chains, replay/fork/resume/child lineage | Side effects must be idempotent and read back; branches do not inherit write approvals |
| Sandboxing / permissions | External code never enters the API process; declarative providers get permissions by grant; shell stays at the controlled executor boundary | External plugins can never obtain K8s mutation, ops execution or secret read |
| Context compaction | Bounded window of events, model calls, receipts and attempts | Raw evidence stays in records; model context only loads relevant fragments |
| Loop evaluator | RecoveryVerifier + skill success criteria | Only live recovery evidence can end a run; model self-reports are not accepted |
| Skills progressive loading | The skill router picks a single primary skill first and combines only when evidence requires | Prevents loading many skills per call and skewed statistics |
| Eval / observability | Skill success rate, incidents solved, failed stages, audit and tracing | Deduplicated by fault chain, not counted per UI poll |

Adoption rationale includes:

- The Microsoft Agent Framework harness: tool loops, per-call history persistence, compaction, todos, modes, approvals, OTel, skills and a completion evaluator.
- LangGraph: interrupt/resume with a checkpointer, and recovery rules that require side effects to be idempotent.
- Temporal: durable execution — long tasks recover from a deterministic point after process, network or host failures.
- Anthropic: simple composable workflows, routing, evaluator-optimizer, and reading ground truth from the environment at every step.
- The official DeepSeek harness: everything is a plugin, Cordis service/event/effect, Profile/Bundle/Patch and append-only session events.

Design references:

- [Microsoft Agent Framework Harness](https://learn.microsoft.com/en-us/agent-framework/agents/harness)
- [Microsoft Agent Framework Durable Extension](https://learn.microsoft.com/en-us/agent-framework/integrations/durable-extension)
- [LangGraph Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [LangGraph Fault Tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)
- [Temporal Durable Execution](https://docs.temporal.io/)
- [Anthropic: Building Effective Agents](https://www.anthropic.com/engineering/building-effective-agents)
- [Anthropic: Measuring AI Agent Autonomy in Practice](https://www.anthropic.com/research/trustworthy-agents)
- [DeepSeek harness official repository](https://github.com/deepseek-ai/deepseek-harness)
- [DeepSeek harness official architecture](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md)

## Topology and blast radius

Topology merges Kubernetes Owner/Service/EndpointSlice/storage relationships, CMDB dependencies and real eBPF flow edges. Impact analysis runs upstream/downstream traversal, critical path and centrality on the directed graph, combining business weight, traffic and resource health into an impact score.

3D rendering uses adaptive quality:

- Auto-orbit stays enabled, briefly yields control while dragging nodes and resumes automatically on release;
- Adjust geometry precision, particle counts and pixel ratio based on node/edge counts and `deviceMemory`;
- Edge curves rebuild only on initialization or drag, no longer creating curves and buffers every frame;
- Canvas rendering pauses when invisible or in a background tab; foreground is capped at 24/30 FPS;
- Canvas label textures dropped from 768×176 to 384×88, releasing texture/material/geometry on destruction.

## Full-stack resource extension contract

The complete code directory, team boundaries, risk-domain entry, adapter examples, API request/response and AI/vibe-coding constraints are in
[The OpsForge code architecture, team collaboration and extension guide](TEAM_ARCHITECTURE_AND_EXTENSION_GUIDE.md).

Three stable interfaces isolate cloud vendors and product details outside the adapters:

| Interface | Purpose | Security boundary |
|---|---|---|
| `POST /api/infrastructure/resources/sync` | CMDB/asset platforms push database, VM, middleware, storage and cloud inventory | Rejects any password/token/key fields; admin mode |
| `POST /api/infrastructure/discover` | Call read-only discovery adapters allowlisted in the ConfigMap | URLs are server-configured only; credentials resolve from Secrets/env |
| `POST /api/infrastructure/scan` | Probes, metric judgment, root cause and skill dry runs | Read-only by default |
| `INFRASTRUCTURE_ACTION_WEBHOOK_URL` | Hands approved actions to DBA/cloud-management/ITSM/script platforms | Human approval, audit, rollback metadata, recovery verification |

The built-in catalog covers Alibaba Cloud, Huawei Cloud, Tencent Cloud, OceanBase/GaussDB/TiDB/Dameng/KingbaseES, RocketMQ/Nacos/Redis/Kafka, Huawei/Sangfor/Inspur storage, and OpenStack/HCI/virtualization. The catalog only declares standard capabilities and never fakes a connection; real status comes from `INFRASTRUCTURE_ADAPTERS_JSON`.

## Maintenance and extension principles

- **Replaceable models**: the planner depends only on an OpenAI-compatible profile; execution state is not stored in model context.
- **Extensible skills**: new problems add a standard skill, an evidence contract, allowed actions and success criteria instead of keyword branches in the main flow.
- **Replaceable transports**: Rancher, kubeconfig and MCP implement the same resource read/write contract; read-after-write always uses the same transport.
- **Extensible providers**: vendor SDKs or enterprise APIs are wrapped in standalone adapters that emit a unified resource schema.
- **Extensible UI**: core features stay in the top-level navigation while platform capabilities are a collapsible submenu; pages load independently per capability module.
- **Backward compatible**: the production Deployment's ConfigMap/Secret, old PVC paths and the current image upgrade flow keep working; the brand migration does not change storage contracts.
- **A single completion semantics**: the model, an API 2xx, or an old Pod being Ready cannot alone declare success; only passing the fresh evidence contract closes the loop.

## Future evolution

1. Replace the single-replica JSON job store with a PostgreSQL/Redis lease or a Temporal-compatible durable backend, enabling multiple API replicas.
2. Publish a standalone SDK and OpenAPI schema for infrastructure adapters and add the Aliyun RAM Role reference implementation.
3. Unify harness events, model calls, tool receipts and skill evaluations into the OpenTelemetry GenAI semantic conventions export.
4. Build a fault-injection baseline: permissions, PVC/PV, OOM, probes, images, DNS/CNI, node pressure, release rollback, database and cloud resource cases.
