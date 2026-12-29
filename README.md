# OpsForge

[![security gate](https://github.com/Hassanzadeh-sd/OpsForge/actions/workflows/security-gate.yaml/badge.svg)](https://github.com/Hassanzadeh-sd/OpsForge/actions/workflows/security-gate.yaml)
[![docs](https://img.shields.io/badge/docs-hassanzadeh--sd.github.io%2FOpsForge-blue)](https://hassanzadeh-sd.github.io/OpsForge/)
[![license](https://img.shields.io/badge/license-PolyForm%20NC%201.0.0-orange)](LICENSE)

![OpsForge](docs/assets/opsforge-banner.png)

**AI-powered infrastructure operations for Kubernetes, Rancher multi-cluster, Linux hosts and hybrid cloud.**
Understand infrastructure. Find root causes. Fix problems safely.

OpsForge connects risk discovery, evidence collection, root cause diagnosis, human approval, controlled change execution, recovery verification and operational learning into one auditable closed loop:

```text
detect → collect evidence → diagnose → skill routing → change preview → human approval
       → execute → same-target readback → stability verification → records / skill effectiveness
                                    ↘ not recovered: keep evidence and try the next strategy
```

An API returning 200, a model claiming success or the old pod still being healthy does not mean the incident is fixed. Only fresh evidence from the real target satisfying the recovery contract closes the loop.

> **Provenance and license.** OpsForge is developed from CISRE (Flawless) 5.6.0 by
> [William-Lu-stack](https://github.com/William-Lu-stack/Flawless) and carries that history with
> gratitude. It is distributed under the PolyForm Noncommercial License 1.0.0, the upstream license.
> That is source-available software, not OSI-approved open source: personal, research and internal
> business use is free, commercial redistribution or commercial productization needs written
> permission from the maintainers. See [LICENSE](LICENSE) and [NOTICE](NOTICE), and
> [Why we forked](docs/WHY_FORK.md) for the full story and difference table.

## What it does

### What OpsForge adds on top of upstream

The first real domain integration ships with the fork:

- **Linux host investigator** ([plugins/host-linux](plugins/host-linux)): a read-only host agent
  covering CPU, memory, disk and inodes, ZFS pools, SMART disk health, systemd units, journal
  errors and backup timers, connected through the standard v1 adapter contract. This powers the
  first MVP use case: *"Investigate why my ZFS pool is degraded."*
- **Five host ops skills**: disk-full, zfs-degraded, high-cpu, oom-killed and backup-failure, in
  standard Agent Skills packages, each mapped to an approval-gated action catalog.
- **English project docs**: roadmap, architecture and structure roadmap, changelog, code of
  conduct and PR template.

Planned next (see the [roadmap](docs/ROADMAP.md)): Prometheus and VictoriaMetrics evidence,
Proxmox and PBS providers, and an Ansible-backed approved executor.

### Inherited from upstream

| Area | What you get |
|---|---|
| SRE Run | Describe an incident; the platform collects pod logs, events, topology and metrics, proposes a controlled remediation plan, waits for your approval, executes and verifies recovery. |
| AI inspection | Scheduled or manual fleet checks ranked by severity, blast radius and evidence confidence. |
| Topology impact | 2D/3D resource dependency graph with flow observation, upstream/downstream impact and blast radius. |
| Skill library | Structured runbooks (symptoms, required evidence, allowed actions, recovery criteria, rollback) that the model must route through. |
| Plugin center | Everything is a plugin: teams deliver providers, skills, typed actions, contract tests and manifests without touching the core. |
| Release governance | SLO targets, error budgets, canary analysis via Argo Rollouts, emergency channel with guardrails. |
| Ops effectiveness | Only incidents proven recovered are counted, with root cause, skill, change and recovery evidence attached. |

Current capability boundaries:

| Domain | State | Integration |
|---|---|---|
| Kubernetes | Full closed loop | Rancher, uploaded kubeconfig, in-cluster ServiceAccount |
| Databases, VMs, storage, middleware, cloud, network | Extension contracts ready | Domain plugins + read-only providers + typed action executors |

"Contracts ready" means the interfaces, permission model, audit and closed-loop semantics exist; it does not mean a specific product is connected. The platform never fakes resource or health data.

## Safety model

Every mutation follows the same chain and nothing can bypass it:

```text
typed action → policy / blast radius → human approval → executor
            → same-target readback → recovery verifier → record
```

- Model output is never an instruction. It is normalized into typed actions from an approved catalog; arbitrary shell, SQL or HTTP mutations are rejected.
- Plugins cannot obtain `kubernetes:mutate`, `ops:execute` or `secrets:read`, and cannot inject code into the API process.
- Auto-remediation is off by default (`AUTO_HEALING_ENABLED=false`, `OPS_MUTATION_ENABLED=false`); high-risk actions always need a human.
- Session events are append-only, redacted and hash-chained for replay, fork, resume and audit.

## Quickstart

One-click local deployment (prefers Docker, falls back to native Python + Node):

```bash
./scripts/quickstart.sh                 # start, then open http://127.0.0.1:8080
./scripts/quickstart.sh --china         # use mainland mirrors for images and packages
./scripts/quickstart.sh doctor          # environment checks
./scripts/quickstart.sh stop
```

Docker Compose directly:

```bash
docker compose up -d --build
```

Native development:

```bash
make venv            # .venv with the hash-locked dependencies
make install-dev     # add pytest and ruff
make verify          # lint + compileall + tests + console build
make run             # full local service group on 127.0.0.1:8080
```

The console needs a model endpoint to reason with, and a cluster to act on: point `LLM_API_BASE` at any OpenAI-compatible endpoint and connect Kubernetes via Rancher, a pasted kubeconfig or an in-cluster ServiceAccount. Copy `.env.example` to `.env` for the full option reference. Nothing is executed against a cluster until you connect one and approve a plan.

### Connecting an assistant

Any OpenAI-compatible endpoint works: DeepSeek, Gemini and Groq free tiers, OpenRouter, or a local Ollama. Example for DeepSeek:

```bash
LLM_API_BASE=https://api.deepseek.com/v1
LLM_API_KEY=your-key  # sanitization-allow: placeholder
LLM_MODEL=deepseek-chat
```

Without a model endpoint the platform still runs: evidence collection, skill matching, verification and every read-only workflow are deterministic. The model adds root-cause narratives and plan generation on top.

### Testing

```bash
make verify        # lint + byte-compile + pytest + console build
make test          # pytest only (301 tests at the time of writing)
```

The security gate in CI additionally runs pip-audit on the hash-pinned lock, Trivy scans on both built images, the public sanitization check and a dry-run install of the lock.

## Repository layout

```text
frontend/modern/src/              React/TypeScript console (Vite)
backend/app/api/features/         API route boundary
backend/app/services/             orchestration, harness, state and domain services
backend/app/adapters/<domain>/    read-only database/VM/storage/middleware/cloud adapters
backend/app/kernel/               stable ports: event journal, lease, job queue, snapshot store
plugins/                          team-owned domain plugins and the provider template
agents/                           model reasoning only; holds no write credentials
mcp_servers/                      Kubernetes typed tools and execution boundary
cmdb/, cloud/, a2a/, openwebui/   topology, cloud adapters, agent-to-agent, adapter services
manifests/                        raw Kubernetes manifests (RBAC, observability, executors)
charts/opsforge/                  Helm chart
scripts/                          quickstart, installers, deploy helpers, local stack runner
tests/                            contract, regression and closed-loop tests; tests/e2e needs a cluster
docs/                             architecture, plugin, deployment and team handbooks (ZH/EN)
```

New domain work should land as a plugin, not as a new branch in the core. The rule of thumb from [AGENTS.md](AGENTS.md): routes in `api/features/`, schemas in `schemas/`, orchestration in `services/`, vendor code in `adapters/<domain>/`, reasoning in `agents/`, typed K8s execution in `mcp_servers/`.

## Documentation

The full documentation set is published at [hassanzadeh-sd.github.io/OpsForge](https://hassanzadeh-sd.github.io/OpsForge/).

- [Why we forked — story and difference table](docs/WHY_FORK.md)
- [User and deployment guide](docs/USER_DEPLOYMENT_GUIDE.md)
- [Linux host agent manual, with real samples](docs/HOST_LINUX_MANUAL.md)
- [Linux host plugin](plugins/host-linux/README.md)
- [Technical architecture](docs/TECHNICAL_ARCHITECTURE.md)
- [Architecture and structure roadmap](docs/ARCHITECTURE.md)
- [Roadmap](docs/ROADMAP.md)
- [Harness plugin development](docs/HARNESS_PLUGIN_DEVELOPMENT.md)
- [DeepSeek harness integration](docs/DEEPSEEK_HARNESS_INTEGRATION.md)
- [Changelog](CHANGELOG.md)
- [Code of conduct](CODE_OF_CONDUCT.md)
- A Chinese project summary is also available in [README.zh-CN.md](README.zh-CN.md).

## Contributing

Read [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md) before your first change. Short-lived branches, conventional commits, contract tests first, and `make verify` green before every handoff. Breaking protocol or schema changes ship as a parallel v2; v1 semantics never change silently.

## Security

Do not open public issues with exploit details; follow [SECURITY.md](SECURITY.md). Never commit credentials, kubeconfigs, tokens or internal URLs. The sanitizer (`scripts/check-public-sanitization.sh`) runs in CI for a reason.

## License

[PolyForm Noncommercial License 1.0.0](LICENSE), inherited from upstream. OpsForge modifications are Copyright 2026 OpsForge Contributors; upstream CISRE contributions remain Copyright 2026 CISRE Contributors as required by the license notices.
