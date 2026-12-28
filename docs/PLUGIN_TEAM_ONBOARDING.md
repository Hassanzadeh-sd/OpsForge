# OpsForge plugin team onboarding handbook

This document is for database, VM/host, storage, middleware, cloud platform and network teams. The goal is not to modify the OpsForge core, but to independently deliver a provider plugin, a set of skills and a controlled execution adapter.

## 1. Mapping to the official DeepSeek harness

OpsForge adopts the key composition principles of the official DeepSeek harness: everything is a plugin, the Service Definition / Provider / Consumer capability seam, `provides` / `requires` dependency injection, event-driven design, reversible lifecycles, Profile / Bundle / Patch, hot reload and an append-only session fact stream.

Production SRE scenarios tighten two more boundaries:

- The official dynamic packages use a JavaScript VM, but the official documentation also states the VM is not a security boundary; OpsForge never imports external code dynamically into the API process and only accepts declarative plugins or isolated remote read-only providers.
- Plugins hold no direct write permissions to Kubernetes, databases or hosts. Real changes always pass a typed action, policy, step-by-step human approval, a controlled executor, same-target read-back and recovery verification.

Team development therefore keeps the "add a plugin, do not touch the core" experience, while production execution rights never spread with plugins.

## 2. What a domain plugin should contain

```text
team-<domain>-sre-plugin/
├── manifest.yaml              # Plugin ID, version, provides/requires, scope, permissions
├── provider/                  # Standalone container; read-only discover/evidence/verify
│   ├── Containerfile
│   ├── service.*
│   └── tests/
├── skills/
│   └── <incident-type>/
│       ├── SKILL.md           # Trigger, evidence, diagnosis, actions, rollback, verification contract
│       └── references/
├── action-catalog.yaml        # Allowed typed actions; arbitrary SQL/shell is forbidden
├── contract-tests/            # Success, missing dependencies, permission denied, timeout, rollback
└── README.md                  # Product scope, limitations, on-call ownership, upgrade compatibility
```

Every capability is designed around three roles:

| Role | Team owns | OpsForge owns |
|---|---|---|
| Service Definition | Stable data contracts and SemVer | Dependency resolution and compatibility gates |
| Provider | Vendor APIs, metrics and domain knowledge | Lifecycle, scope, timeouts, audit |
| Consumer | Skills, action catalog, recovery criteria | Model routing, approval, execution, readback, effectiveness recording |

## 3. The plugin manifest

In "Platform → Plugin hub → Import plugin", pick the database, VM or storage template. Minimal manifest:

```yaml
apiVersion: opsforge.io/v1alpha1
kind: HarnessPlugin
metadata:
  name: team.database-provider
  version: 1.0.0
  description: Database inventory, evidence and verification provider.
spec:
  category: domain
  domains: [database]
  agents: [database]
  scope: global
  priority: 50
  provides:
    - {name: inventory.database, version: 1.0.0}
    - {name: evidence.database, version: 1.0.0}
    - {name: verification.database, version: 1.0.0}
  requires:
    - {name: session.events, constraint: ">=1.0,<2"}
  events:
    - {name: inventory/discovered, mode: observe}
  permissions:
    - service:provide
    - inventory:read
    - evidence:read
    - events:publish
    - ops:propose
    - ui:contribute
  runtime: {type: declarative}
  config: {adapter_contract: database/v1}
  ui: {group: database, title: Database SRE Provider}
```

Declarative plugins register contracts and UI contributions. When live vendor API access is needed, switch runtime to an isolated remote provider:

```yaml
runtime:
  type: remote
  endpoint: http://database-sre-provider.platform.svc.cluster.local:9000/invoke
  operations:
    - {id: discover, read_only: true}
    - {id: collect_evidence, read_only: true}
    - {id: verify, read_only: true}
```

Remote providers require `network:egress`; the image/manifest digest must be added to `HARNESS_TRUSTED_PLUGIN_DIGESTS` and the target host must belong to the cluster `.svc` space or `HARNESS_REMOTE_ALLOWED_HOSTS`. Even trusted, they never get `ops:execute`, `kubernetes:mutate` or `secrets:read`.

## 4. Data contracts

Machine-readable contracts are available from `GET /api/infrastructure/contracts`. Teams must implement:

- `discover`: returns `opsforge.infrastructure.resource/v1`; stable resource IDs, domain, vendor, environment, location and non-sensitive facts.
- `collect_evidence`: returns `opsforge.infrastructure.evidence/v1`; collection time, health, signals, metrics, events, dependencies and collection_errors.
- `verify`: returns `opsforge.infrastructure.verification/v1`; itemized checks, `status` and `recovered`. `recovered=true` is only allowed with `status=completed`.

Credentials resolve only from Kubernetes Secrets, workload identity or the enterprise credential service. Requests, events, manifests, logs and receipts must never contain passwords, tokens, private keys or API keys.

## 5. How the database team starts

Database providers must cover at least:

- Assets: instances, clusters, primary/replica roles, engine versions, business ownership, backup policy;
- Evidence: connectivity, connection utilization, slow SQL summary, lock waits, long transactions, replication lag, tablespace/disk, backup freshness;
- Skills: connection exhaustion, lock blocking, replication lag, capacity risk, backup failure, parameter drift;
- Typed actions: approved action IDs such as `db_kill_session`, `db_apply_parameter_profile`, `db_failover`, `db_expand_storage`;
- Verification: connection rate falls, blocking chains disappear, replication lag returns to normal, high-space watermark resolved, business probes recover and the stability window passes.

Action parameters may only reference the approved profile, session ID or resource ID, never arbitrary SQL. The database team's execution service receives the approved contract sent to `INFRASTRUCTURE_ACTION_WEBHOOK_URL` and returns an `audit_id`, redacted evidence and a rollback_hint; OpsForge then calls the database provider again to verify.

## 6. How the VM/host team starts

VM providers must cover at least:

- Assets: hosts/VMs, OS, resource pools, business ownership, network zones, agent status;
- Evidence: CPU/memory/disk/inodes, processes and systemd, system log summary, network connectivity, file handles, kernel/OOM, snapshot state;
- Skills: disk full, inode exhaustion, service exit, OOM, file handle exhaustion, network unreachable, time drift, certificate expiry;
- Typed actions: action IDs such as `vm_restart_service`, `vm_expand_disk`, `vm_apply_sysctl_profile`, `vm_revert_snapshot`;
- Verification: target service active, business port/probe healthy, original error gone, resource levels restored, no repeated anomaly within the stability window.

VM plugins cannot receive arbitrary shell. Real execution is done by bastions, Ansible/AWX, SaltStack, the virtualization platform or the enterprise script platform, following the action catalog.

## 7. The skill contract

One skill per incident type, declaring at least:

1. `symptoms` and the resources they apply to;
2. `evidence_required`, a progressive evidence order that distinguishes candidate root causes, and an evidence failure policy;
3. Root-cause criteria and counter-evidence;
4. `allowed_actions`, risk, minimal change, idempotency keys;
5. rollback；
6. `success_criteria`, stability windows and the fallback strategy when recovery fails.

Routing first picks a single best-matching primary skill; auxiliary skills are combined serially only when the primary skill clearly lacks another domain's capability. Invocations are counted once per real execution chain, not per UI refresh or candidate match.

The network team connects with the same contract: the provider provides at least topology, interface/link state, loss/latency, routing, DNS, load balancing, ACL/security policy and recent change evidence; actions use typed IDs such as `network_apply_policy`, `network_switch_route` and `network_update_load_balancer`, and arbitrary device commands are forbidden; verification must re-read path reachability, policy hits, link quality and business connectivity.

## 8. Local and integration acceptance

Teams must pass before delivery:

1. Manifest schema, SemVer, dependency and permission validation;
2. Providers fail closed on missing credentials, timeouts, vendor API 5xx and partial data;
3. Uninstalling a plugin fully releases its services and event listeners;
4. Profile switching and hot reload do not restart the SRE core;
5. Unapproved actions cannot execute, and approved parameters and targets cannot be swapped;
6. After the change receipt, evidence must be re-collected; an "API 2xx" never impersonates recovery;
7. Only `verification.recovered=true` enters operational effectiveness;
8. The full chain records plugin, skill, action, approver, receipt, recovery criteria and final result.

Before first production enablement, set `HARNESS_PACKAGE_RUNTIME_WRITE_ENABLED=true` in the ConfigMap to install from the UI; online profile switching additionally needs `HARNESS_PROFILE_RUNTIME_WRITE_ENABLED=true`. If you do not want UI writes, keep both false and let the platform team mount manifests into `HARNESS_PLUGIN_ROOT` and trigger a hot reload.
