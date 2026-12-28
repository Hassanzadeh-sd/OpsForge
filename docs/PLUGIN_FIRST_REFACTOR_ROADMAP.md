# The OpsForge plugin-first refactor roadmap

## Conclusion

OpsForge should refactor into a plugin-first AI SRE application, but not everything should become a plugin, and it should not be rewritten from scratch in one go.

The target shape is "stable kernel + replaceable plugins + domain skills":
- The kernel only owns the agent loop, event storage, capability dependencies, job state, permission policy, human approval, target freezing, audit and recovery completion semantics;
- Shared plugins cover cross-domain capabilities: models, context, knowledge, traces, notifications and CMDB;
- Domain plugins cover discovery, evidence, action adaptation and verification for Kubernetes, databases, VMs, storage, middleware, cloud and network;
- A skill owns the trigger, progressive evidence, root-cause branching, action selection, rollback and success criteria for one incident class;
- The executor is the isolated real-side-effect boundary and cannot be replaced by ordinary plugins or the model.

```text
Domain agent = agent loop + shared plugins + domain plugins + matched skills
```

## Why a refactor is still needed

The current version already has plugin manifests, `provides/requires`, profile/bundle/patch, events, permissions and hot reload, and can create, validate and install declarative plugins from the UI. The Kubernetes loop is executable; other resource domains have contracts and workbenches.

But it remains a transition architecture:

- `backend/app/application.py` still carries the historical compatibility composition and some business functions;
- The Kubernetes provider, executor and verifier are registered as domain plugins, but parts of their implementations still come from existing service modules;
- Non-Kubernetes domains only have the standard contract; concrete product plugins need each specialist group to deliver;
- JSONL session storage fits a single replica; scale-out needs a concurrent event backend and distributed execution leases.

So "a plugin hub exists" does not mean "the whole repository is already pluginized". The refactor is complete when adding a product or an ops capability requires no core directory changes.

## What cannot be plugged in

The following capabilities belong to the trusted computing base (TCB) and are maintained only by the platform core:

1. Credential resolution and redaction;
2. The typed action catalog and target binding;
3. RBAC, risk and blast-radius gates;
4. Item-by-item human approval;
5. Execution leases, idempotency and cancellation;
6. Read back on the same target after the write;
7. Recovery verification and the unique completion semantics;
8. Append-only audit, signature/hash chains and policy enforcement.

Plugins may propose actions, provide facts or fulfill trusted provider contracts, but cannot override or bypass these gates.

## Target directory

```text
backend/app/kernel/                 # Stable kernel; modified only by the platform core team
backend/app/plugin_runtime/         # Manifests, DI, events, lifecycles, profiles
backend/app/contracts/              # Resource/Evidence/Action/Verification v1/v2
plugins/
├── shared/                         # Models, knowledge, traces, notifications, CMDB
├── kubernetes/                     # K8s Provider/Executor/Verifier
├── database/                       # Per-database-product plugins
├── virtual-machine/                # OS/virtualization plugins
├── storage/                        # Array/CSI/file storage plugins
├── middleware/                     # MQ/cache/registry plugins
├── cloud/                          # Public/private cloud plugins
└── network/                        # Switch/routing, DNS, LB, ACL/policy plugins
```

Plugins can be developed in this repository or published in standalone repositories. The production runtime only trusts signed manifests, service contracts and version dependencies — never source locations.

## Progressive migration

### Stage 0: freeze the contracts

- Freeze resource, evidence, action, verification and session event v1;
- Freeze `opsforge.kernel.ports/v1`: event journal, fenced lease, durable queue, CAS snapshot;
- All new features define a contract first; no product branches enter the composition root;
- Build a plugin compatibility matrix and contract tests.

### Stage 1: extract read-only capabilities

- Migrate inventory, logs, metrics, topology and health evidence providers first;
- Add a compatibility adapter to the existing implementation; API and production deployment stay unchanged;
- Using a database or network plugin as the first non-K8s acceptance template.

### Stage 2: extract domain planning and verification

- Move each domain's standardized evidence, action candidates and verifier into plugins;
- Agents depend only on the `inventory.*`, `evidence.*` and `verification.*` service names;
- Skills and plugins connect through capability declarations, never by importing concrete Python modules.

### Stage 3: isolate the executors

- The K8s, database, VM and network executors all run under separate identities/processes;
- Plugins only submit typed actions; the core gate issues one-time execution permits;
- Execution receipts, read-after-write and recovery evidence all enter the same event chain.

### Stage 4: delete the compatibility monolith

- Once all routes and implementations have plugin/service owners, shrink `application.py` step by step;
- Finally keep only app assembly, compatibility redirects and startup lifecycle;
- Using "the core holds no domain branches" as the refactor completion criterion.

## Scaling without touching the business core

```text
Console / API (stateless, horizontally scalable)
        ↓ durable queue
Agent / evidence workers (sharded by tenant / cluster / target)
        ↓ typed action + approval permit
Executor Worker（fencing lease + idempotency key）
        ↓ append event / CAS snapshot
Transactional Event Store + Read Models
```

Local files, in-process locks and inline jobs are just the single-machine implementations of these ports. At scale, swap the infrastructure adapter without changing the agent loop, plugin manifests, skills or the action/verification contracts. Multi-replica must pass `GET /api/harness/scalability` before enablement; the local backend is judged as not distributed-ready to prevent accidental deployment.

## Team acceptance criteria

A plugin only counts as complete when all of the following hold:

1. Install, upgrade and uninstall without modifying core code;
2. Declare provided services, dependencies, applicable agents, permissions and events;
3. Fail closed on missing dependencies, missing credentials, timeouts and upstream 5xx;
4. No plaintext credentials stored and no unredacted raw content returned;
5. Real actions only use platform action IDs with item-by-item approval;
6. Re-collect evidence after the change; success criteria map to the original symptoms;
7. Contract tests cover success, rejection, timeout, rollback and verification failure;
8. Traces can show which agent, plugin, skill and action solved which problem.

## Does this count as "a real AI application"

Yes it counts, but AI does not mean handing all business logic to the model. OpsForge's AI handles multi-hypothesis reasoning, dynamic skill routing, planning and explanation; the harness owns long-running tasks and tool orchestration; plugins provide real-world capabilities to agents; deterministic gates and the verifier constrain side effects. This combination suits production SRE better than "an LLM plus a pile of tool calls".
