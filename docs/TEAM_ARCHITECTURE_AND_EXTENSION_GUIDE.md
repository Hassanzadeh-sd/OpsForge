# OpsForge code architecture, team collaboration and extension guide

This document is the team development baseline of OpsForge. The goal is to let Kubernetes, database, VM, storage, middleware, cloud platform and network teams work in parallel, and to let AI/vibe-coding tools make local changes through stable contracts without knowing the full history and without breaking the production closed loop.

The current state is a plugin-first transition architecture: the plugin runtime and team contracts exist, while the historical compatibility composition root keeps shrinking. Target architecture, trusted kernel boundaries and migration phases: [`PLUGIN_FIRST_REFACTOR_ROADMAP.md`](./PLUGIN_FIRST_REFACTOR_ROADMAP.md).

## 1. Current capability boundaries

| Ops domain | Current state | Existing capabilities | Product connector work |
|---|---|---|---|
| Kubernetes | Full built-in capability | Rancher / kubeconfig / ServiceAccount onboarding; evidence, skills, approvals, read-after-write, Rollout/new Pod/log verification | Skills and regression scenarios keep growing |
| Database | Extension contract ready | Unified entry, inventory, discovery, inspection, skills, OpsJob, approvals, external executors, verification contracts | Each database team implements a read-only adapter and an approved action executor |
| VM / Host | Extension contract ready | Same as above | OS/virtualization teams connect agents, cloud management, bastions or AWX |
| Enterprise storage | Extension contract ready | Same as above | Storage teams connect arrays, CSI, NFS/SAN/Ceph APIs |
| Middleware | Extension contract ready | Same as above | Middleware teams implement adapters per product |
| Cloud resources | Extension contract ready | Same as above | Cloud teams connect workload identity, cloud monitoring and cloud management executors |
| Network | Extension contract ready | Same as above | Network teams connect switches/routing, load balancers, DNS, ACL/security policy and link platforms |

"Contract ready" is not "vendor connected". The UI shows resource counts and adapter status and never fabricates health data.

## 2. User entry points and the unified closed loop

On entering SRE Run or AI Inspection, first pick the infrastructure risk domain to solve. Choosing Kubernetes enters the existing cluster/Namespace/Workload flow; choosing databases, VMs, storage and other domains enters the matching resource workbench. The dropdown at the top switches domains at any time.

```mermaid
flowchart LR
  ENTRY["SRE Run / AI Inspection"] --> DOMAIN{"Select a risk domain"}
  DOMAIN -->|Kubernetes| K8S["Cluster → Namespace → Workload"]
  DOMAIN -->|Database| DB["Database instances / clusters"]
  DOMAIN -->|VM| VM["Hosts / Virtual machines"]
  DOMAIN -->|Storage| ST["Storage systems / pools / volumes"]
  DOMAIN -->|Middleware / cloud| EXT["Matching resource directory"]
  DOMAIN -->|Network| NET["Network devices / links / policy / DNS / LB"]

  K8S --> EVIDENCE["Fresh evidence contract"]
  DB --> EVIDENCE
  VM --> EVIDENCE
  ST --> EVIDENCE
  EXT --> EVIDENCE
  NET --> EVIDENCE
  EVIDENCE --> ROOT["Multi-hypothesis root cause judgment"]
  ROOT --> SKILL["One primary skill first, combined only when needed"]
  SKILL --> GATE["Risk + blast radius + human approval"]
  GATE --> EXEC["Domain executor"]
  EXEC --> READBACK["Read-back on the same target after the write"]
  READBACK --> VERIFY{"Recovery criteria passed?"}
  VERIFY -->|No| ROOT
  VERIFY -->|Yes| RECORD["Closed loop + Records + skill effectiveness"]
```

All domains share the same completion semantics: the model saying "done", the executor API returning 2xx, or the old instance still being healthy never proves recovery. The job closes only when fresh evidence from the real target satisfies the recovery criteria.

## 3. System layering

```mermaid
flowchart TB
  subgraph WEB["OpsForge Console · React/TypeScript"]
    SELECTOR["OperationsDomainSelector"]
    CHAT["SRE Run"]
    INSPECT["AI Inspection"]
    TOPO["Topology / blast radius"]
    LIB["Skill library / ops effectiveness"]
  end

  subgraph API["FastAPI protocol layer"]
    FEATURES["api/features · route ownership"]
    SCHEMAS["api/schemas · input contracts"]
  end

  subgraph CORE["Domain orchestration and harness"]
    SERVICES["services · evidence/planning/state/execution orchestration"]
    HARNESS["Durable Harness + Plugin Harness"]
    AGENTS["agents · model reasoning / algorithms"]
    SKILLS["Skill Registry / Runtime / Memory"]
  end

  subgraph ADAPTERS["Resource and transport adapters"]
    KTRANSPORT["Rancher / Kubeconfig / MCP"]
    IADAPTER["DB / VM / Storage / Middleware / Cloud Adapter"]
    EXECUTOR["Controlled external executor"]
  end

  subgraph DATA["State and evidence"]
    STORE["Job / Audit / Records / Knowledge"]
    OBS["Logs / Events / Metrics / Trace / eBPF / CMDB"]
  end

  WEB --> API --> CORE
  SERVICES <--> HARNESS
  AGENTS --> HARNESS
  SKILLS --> HARNESS
  HARNESS --> KTRANSPORT
  HARNESS --> IADAPTER
  HARNESS --> EXECUTOR
  KTRANSPORT --> OBS
  IADAPTER --> OBS
  HARNESS <--> STORE
```

Core principle: **the model understands and suggests, the harness owns state and gates, adapters own facts, executors own controlled side effects, and the verifier proves recovery.**

## 4. Code directories and ownership

```text
repository/
├── AGENTS.md                         # Repository rules for humans and AI coding agents
├── backend/app/
│   ├── main.py                       # Compatibility entrypoint; no business logic
│   ├── application.py                # Legacy composition root; migrate out only, do not keep adding provider branches
│   ├── kernel/                       # Stable ports, versioned contracts and the scale readiness check
│   ├── api/
│   │   ├── features/                 # Routes declared per capability
│   │   ├── schemas/                  # Pydantic request/response contracts
│   │   └── reliability.py            # Dependency injection boundary of the reliability API
│   ├── services/
│   │   ├── cluster_registry.py       # Rancher/Kubeconfig cluster onboarding
│   │   ├── ops_harness.py            # Persistent state machine and unique completion semantics
│   │   ├── harness_plugins.py        # Pluggable Planner/Skill/Gate/Executor/Verifier
│   │   ├── harness_packages.py       # External plugin packages, service dependencies, Profile/Bundle/Patch and permissions
│   │   ├── harness_scaffold.py       # Complete team plugin project generator
│   │   ├── harness_events.py         # Append-only events, hash chains, replay, forks, recovery, sub-sessions
│   │   ├── ops_execution.py          # Execution orchestration and duplicate prevention
│   │   ├── ops_skill_*.py            # Skill registration, execution, statistics
│   │   ├── infrastructure_providers.py # Compatibility inventory/external adapter orchestration
│   │   ├── progressive_delivery.py   # SRE release governance
│   │   ├── ebpf_flows.py             # Flow data normalization
│   │   └── reliability_store.py      # SLO/records/state persistence
│   └── adapters/
│       ├── contracts.py              # v1 strongly typed resource/evidence/verification contracts
│       ├── registry.py               # In-process adapter registry
│       ├── domains.py                # Risk domain catalog
│       ├── database/                 # Database team directory
│       ├── virtual_machine/          # OS/virtualization team directory
│       ├── storage/                  # Storage team directory
│       ├── middleware/               # Middleware team directory
│       ├── cloud_service/            # Cloud platform team directory
│       └── network/                  # Network team directory
├── agents/                            # Model calls, diagnosis, algorithms; holds no write permissions
├── mcp_servers/                       # Kubernetes typed read/write tools and the allowlist
├── plugins/                           # Shared/domain plugins maintained independently per team
├── frontend/modern/src/
│   ├── main.tsx                       # App assembly and top-level navigation
│   ├── UnifiedPages.tsx               # Shared capability pages
│   ├── components/OperationsDomainSelector.tsx
│   ├── components/OpsPlanPanel.tsx
│   └── lib/api.ts                     # Front-end API boundary
├── manifests/                         # Native Kubernetes deployment
├── charts/                             # Helm releases
├── deploy/                             # Optional controllers/dependencies
├── tests/                              # Contract, unit, regression and E2E
├── scripts/                            # Build, deploy, fault injection and checks
└── docs/                               # Architecture, deployment and development documents
```

### 4.1 What not to expand any further

`backend/app/application.py` is the historical compatibility composition root, kept so the production start command and legacy test patch points stay unchanged. New capabilities land in this order:

1. Define inputs and outputs in `schemas/`;
2. Implement in `services/` or `adapters/<domain>/`;
3. Register routes in `api/features/`;
4. Perform minimal dependency wiring only in the composition root;
5. Add contract tests for the interface and failure paths.

Never add vendor SDK calls, SQL, SSH, field branches or large business algorithms to the composition root again.

`kernel/` is the stable ABI of the trusted kernel. Domain plugins depend only on `opsforge.kernel.ports/v1` and must not bind directly to file storage, in-process locks or a specific queue client. Before multi-replica deployment, `/api/harness/scalability` must pass; events, lease, queue and snapshot must all use distributed implementations.

## 5. The existing Kubernetes closed loop (do not break it)

```text
Select cluster/Namespace/Workload
  -> Current Pod state; current logs first, --previous only when unavailable
  -> Events + live Workload YAML + storage/dependency evidence
  -> LLM multi-hypothesis judgment + skill router
  -> Minimal non-root approach; escalate to root and further strategies only on failure with supporting evidence
  -> Step-by-step human approval
  -> Rancher / kubeconfig / MCP execute against the real target
  -> Read UID/resourceVersion/generation and patched fields over the same channel
  -> Wait for the new ReplicaSet/Pods
  -> Verify the new Pod is Ready, the rollout converged, restarts stable, current errors gone, business probes healthy
  -> If not recovered, switch strategy; only recovery writes Records
```

Verification only uses `--previous` logs to trace the root cause, and never treats old logs as the new Pod still failing. If the Rancher current-log endpoint returns 400 while the new Pod identity, Ready state, Workload rollout and restart stability all hold, those live state evidence pieces may replace log transport evidence. Kubernetes Warning Events that have not expired cannot permanently block the loop either; the continuous stability window re-samples Pod state, rollout and restart counts, and a real relapse immediately revokes the recovery conclusion.

Transport must always use the job-bound `cluster_id`. Read-after-write must use the same channel as the change; the change must not go through Rancher while verification goes through the local cluster.

## 6. The non-Kubernetes adapter contract

The authoritative implementation and examples are in [`backend/app/adapters/README.md`](https://github.com/Hassanzadeh-sd/OpsForge/blob/main/backend/app/adapters/README.md). Machine-readable contract:

```http
GET /api/infrastructure/contracts
GET /api/operations/domains
```

Protocol versions:

| Contract | Version | Meaning |
|---|---|---|
| Adapter | `opsforge.infrastructure.adapter/v1` | Adapter identity, domain, capabilities and the read-only constraint |
| Resource | `opsforge.infrastructure.resource/v1` | Unified asset identity and non-sensitive facts |
| Evidence | `opsforge.infrastructure.evidence/v1` | Timestamped signals, metrics, events, dependencies and collection errors |
| Verification | `opsforge.infrastructure.verification/v1` | Itemized recovery criteria after real read-back |

### 6.1 Domain evidence and recovery contracts

| Domain | Collect at least | Verify at least |
|---|---|---|
| Database | Connectivity, role, connections/sessions, slow SQL, locks, replication, capacity, backup, recent changes | Connectivity, replication/lock/capacity metrics, business read/write probes, error rate |
| VM | Agent, CPU/memory, disk/inode, services, network, system logs, baseline, recent changes | Agent online, services healthy, pressure relieved, business probes, error rate |
| Storage | System/pool/volume/path, capacity, latency/IOPS, ACL, snapshots, replication, recent changes | Path/volume online, capacity safe, latency recovered, consumer mounts, business probes |
| Middleware | Cluster health, backlog, client errors, capacity, recent changes | Cluster health, backlog recovery, producer/consumer probes |
| Cloud resources | State, quotas, network policy, monitoring, recent changes | Resource health, quota safety, network/business probes |
| Network | Topology, interfaces/links, loss/latency, routing, DNS, LB, ACL/policy, recent changes | Path reachable, link quality, policy hits, DNS/LB health, business connectivity |

### 6.2 Integration A: CMDB/asset platform push

It fits onboarding resources first, without installing vendor SDKs into OpsForge.

```http
POST /api/infrastructure/resources/sync
Content-Type: application/json

{
  "provider": "enterprise-cmdb",
  "source": "daily-sync",
  "replace": false,
  "resources": [
    {
      "id": "db-prod-01",
      "type": "database",
      "subtype": "mysql",
      "name": "order-db-primary",
      "environment": "production",
      "business_service": "order",
      "criticality": "high",
      "host": "db.example.com",
      "port": 3306,
      "metrics": {"connections_percent": 82}
    }
  ]
}
```

Requests must not contain passwords, tokens, API keys, private keys or reconstructable DSN credentials.

### 6.3 Integration B: standalone HTTP adapter

It fits independent deployment and upgrade per domain team. Register the allowlist in the server ConfigMap:

```json
[
  {
    "id": "database-platform",
    "provider": "enterprise-dba-platform",
    "display_name": "Database Platform",
    "resource_types": ["database"],
    "regions": ["region-a"],
    "discovery_url": "https://adapter.example.com/v1/discover",
    "auth_env": "DATABASE_ADAPTER_TOKEN",
    "enabled": true
  }
]
```

The request with which OpsForge calls an adapter:

```json
{
  "contract_version": "opsforge.infrastructure.discovery/v1",
  "adapter_id": "database-platform",
  "account_ref": "production",
  "resource_types": ["database"],
  "regions": ["region-a"],
  "read_only": true
}
```

`auth_env` points at a Secret-injected environment variable; neither the browser nor the request carries credentials.

### 6.4 Integration C: in-process Python adapter

Implement the `discover`, `collect_evidence` and `verify` of `ReadOnlyInfrastructureAdapter` and register it explicitly from the composition root. The strongly typed registry rejects write capabilities, wrong types and facts containing sensitive fields. It fits low-dependency read-only connectors, not conflicting or high-privilege vendor SDKs.

## 7. The unified change executor contract

Non-K8s adapters have no write methods. Approved actions are received by `INFRASTRUCTURE_ACTION_WEBHOOK_URL`:

```json
{
  "action": "db_apply_parameter",
  "resource": {
    "id": "db-prod-01",
    "type": "database",
    "name": "order-db-primary",
    "provider": "enterprise-dba-platform"
  },
  "parameters": {"approved_profile_id": "db-profile-17"},
  "reason": "connections keep exceeding the safe threshold; evidence points to insufficient parameters",
  "risk": "high",
  "rollback": "Restore the parameter snapshot from before the approval",
  "operator": "authenticated-operator",
  "plan_id": "ops-job-id",
  "evidence": {"connections_percent": 94},
  "confirmation": {"human_confirmed": true, "stepwise_confirmation": true}
}
```

The executor returns:

```json
{
  "status": "completed",
  "audit_id": "change-ticket-id",
  "executor": "dba-platform",
  "message": "Approved action completed",
  "evidence": {"target_version": "configuration-revision"},
  "rollback_hint": "restore configuration snapshot"
}
```

The executor only accepts action catalog IDs with structured parameters, never arbitrary SQL/shell. A receipt is evidence that "the action completed"; OpsForge still calls the adapter to re-collect evidence before judging "the incident recovered".

## 8. The stable API list

| API | Purpose | Compatibility |
|---|---|---|
| `GET /api/operations/domains` | Front-end risk domain menu, resource counts, integration status | v1 allows additive fields |
| `GET /api/infrastructure/contracts` | Machine-readable adapter contract | Versioned |
| `GET /api/infrastructure/providers` | Resource types, providers, adapters and configuration summary | Compatible with old clients |
| `GET /api/infrastructure/resources?resource_type=...` | Query non-K8s resources | Compatible with old clients |
| `POST /api/infrastructure/resources/sync` | Push non-sensitive assets | Max 5000 per call |
| `POST /api/infrastructure/discover` | Call server-configured read-only discovery adapters | URL/credentials cannot be specified by the request |
| `POST /api/infrastructure/scan` | Read-only probes, findings, skills and dry runs | Never executes changes directly |
| `POST /api/ops/jobs` | Create a persistent ops job | Shared by all domains |
| `POST /api/ops/jobs/{id}/approve-step` | Approve step by step | Old approvals are never reused for changed patches |
| `POST /api/ops/jobs/{id}/cancel` | Human interruption | Audit retained |
| `GET /api/harness/runtime` | Live state of plugins, services, profiles, permissions and the event store | Read-only |
| `GET /api/harness/profiles` | Profile/Bundle/external package catalog | Read-only |
| `POST /api/harness/profiles/activate` | Switch the composition layer | Off by default; explicit opt-in and audited |
| `POST /api/harness/plugins/reload` | Rediscover mounted directories | Loads no arbitrary in-process code |
| `POST /api/harness/plugins/scaffold` | Download a complete plugin project: Provider + skills + tests + Docker/K8s | Generated code is read-only and unimplemented by default; no production write permissions |
| `POST /api/harness/services/{service}/invoke` | Call a read-only operation declared by a signed remote provider | Pinned targets, operation allowlist, timeout/size limits |
| `GET /api/harness/sessions/{id}/events` | Events, hash integrity and sub-sessions | Redacted |
| `POST /api/harness/sessions/{id}/fork` | Branch from an event boundary | Does not reuse change approvals |
| `POST /api/harness/sessions/{id}/resume` | Restore the projection from persisted events | Does not auto-approve writes |

Compatibility rule: v1 only allows additive optional fields; renaming fields, changing default semantics, weakening approvals or reinterpreting `completed/recovered` is not allowed. Breaking changes ship as a parallel `/v2`, and v1 stays for at least one full release line.

## 9. Parallel team development boundaries

| Team | Can modify independently | Needs core team review |
|---|---|---|
| K8s SRE | Kubernetes skills, evidence parsing, K8s E2E | Action catalog, approvals, completion semantics, transport contracts |
| Database | `adapters/database/`, DB skills, DB tests/docs | New action IDs, executor contracts, common Resource fields |
| VM/OS | `adapters/virtual_machine/`, VM skills, VM tests/docs | Shell actions, host high privileges, restart/snapshot risk policy |
| Storage | `adapters/storage/`, storage skills, tests/docs | Delete/restore/switch and other high-risk actions |
| Middleware | `adapters/middleware/`, product skills | Public contracts and cross-domain dependency semantics |
| Cloud platform | `adapters/cloud_service/`, cloud resource skills | Identity, quotas, security groups and high-risk actions |
| Network | `adapters/network/`, network skills | Topology, links, routing, DNS, LB, ACL and controlled network actions |
| Front end | Risk domain workbenches and domain components | Top-level routing, OpsJob state semantics, approval interactions |
| Platform core | Harness, contracts, execution, verification, records, versioning | — |

A domain team's PR should not refactor the harness, the top-level navigation and another domain adapter at once. Cross-domain capabilities start with a design record, then split into independently mergeable contract, backend, front-end and connector PRs.

## 10. The AI / vibe-coding safety workflow

The repository root `AGENTS.md` is the minimal context for Codex, Claude Code and similar coding agents. Every task should state "domain, contract version, allowed directories, acceptance tests"; recommended prompt:

```text
Add a read-only <domain> adapter for <product> in the OpsForge repository.
First read AGENTS.md, TEAM_ARCHITECTURE_AND_EXTENSION_GUIDE.md and the matching adapter README.
Only modify backend/app/adapters/<domain>/, the matching tests and docs; approval, execution and completion semantics must not change.
Implement discover/collect_evidence/verify; credentials resolve only through Secret references.
Add tests for success, timeout, redaction, return types and recovery failure, then run the full pytest suite.
```

Coding agents must not decide the following on their own:

- Bypassing human approval or turning high-risk actions automatic;
- Turning the adapter into a writable connector;
- Declaring recovery from an API 2xx;
- Handing SQL/shell/URLs to the model for execution;
- Changing the meaning of v1 fields, removing old environment variables or migrating production persistence paths;
- Writing real intranet information and keys into code, documents or tests;
- Overwriting other people's uncommitted changes.

## 11. Definition of Done for a new adapter

A connector only counts as complete when:

- Resource IDs are stable; repeated discovery creates no duplicate assets;
- `discover` is read-only and supports timeout, pagination, rate limiting and partial failure;
- `collect_evidence` carries collection time, source, units, errors and freshness;
- Evidence never contains credentials and error messages are redacted;
- The skill declares required evidence, allowed actions, risk, rollback and recovery criteria;
- All write actions enter OpsJob with step-by-step human approval;
- The executor carries idempotency keys, audit IDs, timeouts and rollback hints;
- `verify` re-reads the real target and distinguishes success, failure and unknown;
- Records can show the incident, target, skill, action, approver, duration and verification evidence;
- Unit/contract/timeout/redaction/failure/E2E tests pass;
- `python -m pytest tests` and the frontend `npm run build` pass;
- Documents and examples contain no organizational internal information.

## 12. Recommended evolution order

1. The database team first onboards assets through inventory sync, then implements one read-only database adapter and 3 high-frequency skills (connection exhaustion, replication lag, lock waits).
2. The VM team connects an enterprise agent or cloud management platform, covering disk-full, service exit and CPU/memory pressure first.
3. The storage team connects capacity/paths/latency first, then adds approved actions for expansion, ACLs and snapshots plus consumer-side verification.
4. Once each domain stabilizes, migrate the matching compatibility logic from the shared `infrastructure_providers.py` into standalone adapters; keep the old API and environment variables working during the migration.
5. Finally add orchestration skills for cross-domain incidents such as "database slowness caused by storage latency" or "a VM incident affecting a K8s external dependency", still with staged approval so the blast radius does not grow.

This route lets teams divide work today without rewriting the existing Kubernetes production chain at once.
