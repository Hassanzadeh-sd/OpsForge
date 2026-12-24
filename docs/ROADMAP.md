# OpsForge Roadmap

OpsForge grows from the CISRE (Flawless) 5.6.0 fork into an AI-powered SRE
assistant for the whole infrastructure stack: Linux and servers, containers,
monitoring, storage, virtualization and networking. Agents investigate and
recommend; approved executors change. This roadmap adapts the original six
week plan to what the upstream architecture already provides, and it is
deliberately conservative: one real domain at a time, always through the
existing plugin and adapter conventions.

Status legend: done, in progress, planned.

## Milestone 1: Foundation (done)

- Fork CISRE 5.6.0, rename to OpsForge, keep the upstream license and notices. (done)
- English project entry docs, structure roadmap, pyproject and Makefile, pytest and ruff in CI. (done)
- Verified baseline: 275 unit tests, console build, hash-locked installs. (done)
- Documented upstream capabilities and limits in docs/ARCHITECTURE.md. (done)

## Milestone 2: Linux integration (done as the first MVP)

The Linux host integration is the first real domain, delivered through the
upstream adapter contract instead of a new parallel stack:

- plugins/host-linux: read-only host agent (CPU, memory, disk and inodes,
  ZFS pools, SMART, systemd, journal, network, backup timers) with token
  auth, fixed command whitelist and fail-closed evidence. (done)
- backend/app/adapters/virtual_machine/linux_host.py: first in-process
  adapter; hosts register from HOST_AGENTS_JSON and appear in the inventory. (done)
- Five ops skills: disk-full, zfs-degraded, high-cpu, oom-killed,
  backup-failure, imported through the standard skill library. (done)
- CPU and memory investigation, disk and filesystem analysis, systemd
  diagnostics, journal analysis and network facts are covered by the agent
  collectors; deeper automated root-cause correlation lands with milestone 3. (in progress)

## Milestone 3: Monitoring (planned)

- Prometheus integration: query alert and metric evidence for host and
  cluster resources from the existing PROMETHEUS_URL wiring. (planned)
- VictoriaMetrics: same adapter, VM speaks the Prometheus query API. (planned)
- Grafana alert investigation: map alert labels to resources and skills. (planned)
- Metric and log correlation: join host agent evidence with Prometheus
  ranges so findings carry both. (planned)
- Alert-based investigation: feed alertmanager payloads into SRE Run. (planned)

## Milestone 4: Storage and virtualization (partially done)

- ZFS pool and disk health: shipped in the host agent (zpool status/list,
  smartctl health, disk error journal). (done)
- SMART monitoring: shipped in the host agent. (done)
- Proxmox node and VM health: planned as a proxmox provider plugin speaking
  the Proxmox VE API, same contract, read-only first. (planned)
- PBS backup investigation: planned on top of the backup evidence type and
  the backup-failure skill. (planned)
- RAID (mdadm) health: planned as an extra host agent collector. (planned)

## Milestone 5: Safe remediation (planned)

The safety chain already exists (typed action, policy, human approval,
executor, readback, verification). What remains:

- Ansible integration: an approved executor plugin that runs reviewed
  playbooks as the INFRASTRUCTURE_ACTION_WEBHOOK_URL target, so the host
  action catalog actions become executable through Ansible. (planned)
- Suggested remediation commands: skill-driven playbooks per action id. (planned)
- Execution audit logs and post-remediation verification: already enforced
  by the platform; per-action runbooks document the rollback. (in progress)

## Milestone 6: Release v0.1.0 (planned)

- Dashboard and UX pass for the host inventory and evidence pages. (planned)
- English console strings with the i18n module from docs/ARCHITECTURE.md. (planned)
- Docker Compose deployment story for control plane plus agents. (planned)
- Integration and security tests: extend tests/e2e with a host agent
  scenario against a sandbox host. (planned)
- Publish OpsForge v0.1.0 with signed images and an SBOM. (planned)

## Response to the first independent engineering review (2026-12)

A static engineering review of the upstream repository scored the inherited
codebase 7/10 on architecture, 5/10 on maintainability and 5/10 on packaging.
Its verdicts are incorporated as follows.

Adopted in this repository now:

- One identity: OpsForge everywhere, upstream license and notices preserved. (done)
- Linux and ZFS as the first real domain through the existing adapter contract,
  Kubernetes-first work deferred until the investigation engine proves itself. (done)
- Python 3.11 alignment: containers, lock generation and CI now target one
  version, and CI verifies requirements.lock is current with uv. (done)
- Executable security guarantees: tests/test_security_invariants.py asserts
  redaction, the approval chain, typed actions with rollback notes and the
  recovery-proof rules, instead of only documenting them. (done, extend with
  failure-injection tests for leases, fencing tokens and approval expiry)
- English UI and a Lens-style theme. (done)
- The modular decomposition of application.py, one domain at a time. (planned,
  see docs/ARCHITECTURE.md)

Deliberately rejected, per the review's own advice:

- One microservice per feature, Kafka/Redis/PostgreSQL by default. The kernel
  ports already allow them behind contracts when scale demands it.
- A plugin marketplace before the plugin contract is stable.
- A richer dashboard before the investigation engine and CLI work.

Planned next (packaging phase): a Typer CLI (`opsforge investigate`,
`opsforge doctor`) installable with pipx, uv.lock as the single dependency
definition, MkDocs documentation site, compose with independent service
lifecycles for the API and workers, and GitHub Releases with SBOM and signed
images.

## Principles that do not change

1. Adapt to upstream conventions; never fork the concepts. New domains are
   plugins plus adapters, not new top-level trees.
2. Read-only first. Every domain starts with discovery, evidence and
   verification before any action exists.
3. Generic enough for other engineers: integrations are configuration
   (targets JSON, agents, manifests), never hard-wired to one infrastructure.
4. Evidence before action, verification before closure, human approval
   before mutation. Always.
