# OpsForge harness plugin development and operations handbook

The official DeepSeek harness's plugin, service seam, event, profile/bundle/patch and dynamic extension designs are mapped into this runtime; the cross-team database/VM/storage onboarding list is in [PLUGIN_TEAM_ONBOARDING.md](./PLUGIN_TEAM_ONBOARDING.md).

## 1. Goals and boundaries

OpsForge has landed the DeepSeek harness's core composition ideas in the existing production operations control plane: capabilities are provided as plugins, consumers depend only on service names; profiles compose bundles in order and apply patches; plugin load, unload, events and ops stages are written into an append-only session event stream.

This does not hand Kubernetes write permissions to third-party plugins. Any real change still must follow OpsForge's fixed chain:

`typed action → policy/risk → human approval → executor → same-target readback → recovery verifier → record`

External plugins cannot register `kubernetes:mutate`, `ops:execute` or `secrets:read`, and cannot run arbitrary Python inside the API process. To connect execution against enterprise systems, implement a separate isolated service that OpsForge calls through its trusted provider/adapter contract.

## 2. Directory contract

The default root directory comes from `HARNESS_PLUGIN_ROOT`, set to `/var/lib/opsforge/harness` in production manifests; it lives on the API's runtime-store PVC:

```text
harness/
├── packages/
│   └── database-risk-provider.yaml
├── bundles/
│   └── fullstack-readonly.yaml
└── profiles/
    └── team-production.yaml
```

Examples live in `examples/harness/`. Drop the matching files into the directories above and call `POST /api/harness/plugins/reload` to discover them — no core image change, recompile or release needed.

## 3. Plugin declaration

Plugins must declare a stable ID, semantic version, provided/required services, event modes, scope and permissions:

```yaml
apiVersion: opsforge.io/v1alpha1
kind: HarnessPlugin
metadata:
  name: team.database-inventory
  version: 1.2.0
spec:
  category: domain
  domains: [database]
  agents: [database]
  scope: global
  provides:
    - name: inventory.database
      version: 1.2.0
  requires:
    - name: session.events
      constraint: ">=1.0,<2"
  events:
    - name: inventory/discovered
      mode: observe
  permissions: [service:provide, inventory:read, events:publish]
  runtime: {type: declarative}
```

The runtime resolves dependencies and version constraints first. Missing dependencies keep the plugin in `pending_dependencies`; denied permissions set `policy_denied`; it never continues with default full permissions.

Supported event modes:

- `observe`: observe only, never changes downstream payloads;
- `serial`: handled serially by priority;
- `parallel`: observe in parallel;
- `waterfall`: middleware-style monotonic gates; limits can be added, later gates cannot be bypassed.

Scopes can be `global`, `agent:<id>`, `job:<id>` or `cluster:<id>`. Closer scopes win when resolving services; global providers remain the fallback.

Plugins must also complete categorization: shared plugins use `category: shared`, `domains: [common]`, `agents: [all]`; resource-specific plugins use `category: domain` declaring kubernetes, database, virtual-machine, storage, middleware, cloud or network. Domain agents themselves use `category: domain-agent`. The runtime composes an agent as "shared plugins + domain plugins + skills" and never loads a database plugin into the network agent.

## 4. Profiles, bundles and patches

A bundle is an ordered plugin collection with default patches. Profiles stack bundles in order and then apply their own patch:

```yaml
apiVersion: opsforge.io/v1alpha1
kind: HarnessProfile
metadata: {name: team-production}
spec:
  bundles: [fullstack-readonly]
  plugins: [team.extra-provider]
  patches:
    - id: team.database-inventory
      priority: 80
      config: {region: primary}
    - id: team.old-provider
      enabled: false
```

One service can have multiple providers. The runtime picks the current provider by scope, priority and registration order, so development and production can use different models, evidence sources and database/VM/storage adapters without environment branching in consumer code.

Online profile switching is off by default. After confirming your governance model, set:

```yaml
HARNESS_PROFILE_RUNTIME_WRITE_ENABLED: "true"
HARNESS_PACKAGE_RUNTIME_WRITE_ENABLED: "true"
```

Afterwards operate in "Platform → Plugin hub → Plugins and profiles" or call `POST /api/harness/profiles/activate`. Switching and reloading both write into the audit event stream.

## 5. Permissions and isolation

External declarative plugins may request by default:

`service:provide`、`events:publish`、`ui:contribute`、`inventory:read`、`evidence:read`、`model:invoke`、`ops:propose`

File reads/writes, networking and subprocesses are privileged capabilities. Their signed digests must be listed in `HARNESS_TRUSTED_PLUGIN_DIGESTS` and the permissions also listed in `HARNESS_TRUSTED_PLUGIN_PERMISSIONS`. Even with a valid signature, `kubernetes:mutate`, `ops:execute` and `secrets:read` remain reserved for the core.

This makes professional boundaries clearer: the platform team does not pretend to be database experts, and the database team does not maintain agent event systems and approval UIs.

A signed remote provider can declare read-only JSON operations:

```yaml
runtime:
  type: remote
  endpoint: http://database-provider.opsforge.svc.cluster.local:9000/invoke
  operations:
    - {id: discover, read_only: true}
    - {id: collect_evidence, read_only: true}
```

Targets must be in-cluster `.svc` addresses or whitelisted in `HARNESS_REMOTE_ALLOWED_HOSTS`; redirects are forbidden, timeouts cap at 30 seconds and responses at 1 MiB. The entry point is `POST /api/harness/services/{service}/invoke`. Operations marked non-read-only are never registered; real changes must move into the OpsJob approval execution chain.

## 6. Event sourcing, replay and branching

The ops harness persists `opsforge.session-event/v1` at every stage: events carry session, sequence, parent, phase, plugin/tool, target and the previous event's hash. Sensitive fields and bearer values are redacted before writing.

Interfaces:

- `GET /api/harness/sessions`: the session index;
- `GET /api/harness/sessions/{id}/events`: events, integrity and sub-sessions;
- `GET /api/harness/sessions/{id}/replay`: rebuild the projection from events;
- `POST /api/harness/sessions/{id}/fork`: branch from a chosen event;
- `POST /api/harness/sessions/{id}/resume`: write a resume point and return the latest projection.
- `GET /api/harness/sessions/{id}/trace`: inspect context, model summaries, skills, plugins, tools, approvals, changes and verification spans;
- `DELETE /api/harness/sessions/{id}`: writes an audit tombstone for leaf branches; root sessions, running sessions and sessions with children cannot be deleted.

The front end's "Platform → Plugin hub" offers two entry points: a visual form that generates a declarative manifest, or describing the goal and letting the current model draft a plugin validated against schema/permissions. The model only generates declarations and orchestration metadata; it cannot obtain credentials, bypass approvals or execute arbitrary code. Plugin details show trigger conditions, service dependencies, security boundaries and recent invocations.

After the manifest validates, click "download the complete plugin project", or call:

```http
POST /api/harness/plugins/scaffold
Content-Type: application/json

{"manifest": "<HarnessPlugin YAML>"}
```

The returned ZIP already contains a standalone FastAPI provider, `SKILL.md`, contract tests, a Dockerfile, a hardened Kubernetes Deployment/Service, the security boundary notes and a `pyproject.toml`. The scaffold provider defaults to read-only and returns `implemented: false`, so a template not yet connected to a vendor system cannot be mistaken for a real capability. Teams only implement `discover`, `collect_evidence`, `verify` and a typed `propose` in the provider — no need to copy the agent loop, approvals, event stream, traces, concurrency control or the recovery state machine.

The production API still requires a single replica until a distributed execution lease and an event backend supporting cross-process serialized appends are connected. The current JSONL fact stream and OpsJob snapshots complement each other: the former handles audit/replay, the latter fast page reads and existing failure recovery.

## 7. The acceptance checklist

1. After adding package files, plugins and services appear at runtime without core code changes;
2. Plugins do not activate when dependency versions are unsatisfied;
3. A profile patch can switch a service's provider;
4. Uninstall/reload releases events and service registrations in reverse order;
5. Unsigned privileged plugins fail closed;
6. Ops events stay readable after restarts with verifiable hash chains;
7. A fork creates a parent/child relationship; replay/resume can rebuild stage state;
8. All K8s writes stay step-by-step approved, read back after the write, and closed with new Pod recovery evidence.
9. A downloaded plugin project passes its contract tests standalone and never fakes success without the real provider connected.
