# OpsForge Architecture and Structure Roadmap

This document is the working map for turning the inherited CISRE 5.6.0 codebase into the OpsForge
project: what the structure looks like today, what stays, what is a hotspot, and the order in which
the hotspots get decomposed. Numbers were measured at the 2026-12-24 rename baseline.

## 1. Inherited state, measured

| Metric | Value |
|---|---|
| Tracked files | 236 |
| Python | 121 files, ~54.8k lines |
| Console (React/TypeScript) | ~9.0k lines across 8 source files |
| Tests | ~11.3k lines, 275 unit/regression tests, all green at baseline |
| Biggest module | `backend/app/application.py`, 20,635 lines, 420 top-level functions, 0 classes |
| Console biggest files | `main.tsx` 189.7kB, `UnifiedPages.tsx` 153.7kB, `styles.css` 194.9kB |
| Docs | 16 files, 14 of them Chinese-only |

## 2. What is already good and must not be regressed

The inherited structure is genuinely solid in its seams. These are load-bearing:

1. **Stable kernel ports.** `backend/app/kernel/ports.py` fixes four replaceable ports
   (`opsforge.kernel.ports/v1`): append-only event journal, fenced lease, bounded job queue,
   CAS snapshot store. Business code depends on contracts, not on PostgreSQL/Redis/Kafka.
2. **Read-only adapter boundary.** Vendor integrations live under `backend/app/adapters/<domain>/`
   and are read-only by contract; mutations only leave through the typed OpsJob executor.
3. **Plugin-first runtime.** `provides`/`requires` manifests, profiles, bundles, hot reload and
   category/domain/agent declarations already work; new domains should require zero core edits.
4. **The approval chain.** `typed action → policy → human approval → executor → same-target
   readback → recovery verifier → record` is enforced in code and asserted by tests. Nothing
   optimizes past it.
5. **Hash-locked installs.** `requirements.lock` (uv-generated, hashed) plus the sanitization and
   Trivy gates in CI are the supply-chain backbone.

## 3. Hotspots and decomposition plan

### 3.1 `backend/app/application.py` (20,635 lines)

It is the legacy composition root: route declarations, request models, business logic and global
state in one module. The docstring of the file itself forbids adding new behavior to it; upstream
already started extracting (`api/features/`, `services/`, `schemas/`, `domain/`). Section map at
baseline:

| Lines (approx) | Section | Extraction target |
|---|---|---|
| 1 to 150 | imports and env | shrinks as sections leave |
| 150 to 570 | App setup, CORS, lifespan | `api/app_factory.py` |
| 570 to 612 | Service registry (A2A/MCP/adapter URLs) | `services/service_registry.py` |
| 612 to 1048 | Shared HTTP client and helpers | `services/http_client.py` |
| 1048 to 1076 | Static files | app factory |
| 1076 to 1141 | `/health`, `/api/health`, `/readyz` | `api/features/system.py` (exists, extend) |
| 1141 to 3311 | Chat / diagnosis (SRE Run streaming) | `services/sre_run.py` + `api/features/sre_run.py` |
| 3311 to ~19928 | The unnamed middle: AI inspection, ops execution engine, skills runtime, evidence, remediation plans, approvals | the big prize; split in the order below |
| 19928 to 20110 | Incidents / post-mortems / alert history APIs | `api/features/incidents.py` |
| 20110 to 20302 | Unified integrations and observability | `api/features/integrations.py` |
| 20302 to 20361 | Dashboard stats | `api/features/dashboard.py` |
| 20361 to 20622 | Fallbacks and SPA routing | app factory |
| 20622 to end | `main` | stays trivial |

Order of attack for the unnamed middle, each step one PR, each step test-covered:

1. **State first.** Every module-level mutable global (stores, registries, locks) moves behind a
   small context object in `services/state.py`. Tests monkeypatch module attributes today; keep
   `backend/app/main.py`'s `sys.modules` alias so existing monkeypatches keep working during the
   move.
2. **Skills runtime** (matches `ops_skill_runtime.py` and `ops_skill_registry.py` which are already
   extracted): move the remaining matching/persistence glue out.
3. **Inspection** (AI patrol): findings model, prioritization, scheduling → `services/inspection.py`.
4. **Ops execution** (plans, approvals, executors, verification): the largest chunk. It already has
   `ops_execution.py`, `ops_harness.py`, `release_execution.py` neighbors; extract one verb at a
   time (plan → approve → execute → verify → record) behind the existing service interfaces.
5. **Chat/SRE Run streaming** after the engine it calls is out.

Guardrail: `python -m pytest tests` and `python -m compileall` must stay green after every step;
the compatibility entrypoint test (`tests/test_compatibility_entrypoint.py`) is the canary.

### 3.2 Console monolith (`frontend/modern/src`)

Three files carry almost everything. Split by feature page, not by technical layer:

```text
src/
  app/            shell, routing, theme, api client
  features/
    sre-run/      chat, plans, approvals, execution stream
    inspection/   AI patrol queue and detail
    topology/     2D/3D graph, impact analysis
    skills/       skill library editor and match tester
    plugins/      plugin center and generator
    governance/   release governance, SLO, error budget
    lab/          model lab, knowledge, observability pages
  components/     shared UI primitives
```

`api.ts` grows into one typed client module per backend feature so a backend extraction has a
matching frontend seam. The user-facing strings are Chinese; introduce an i18n module
(`features/i18n/`) when the English UI work starts so copy moves once, not per refactor.

### 3.3 Documentation and UI language

The product docs are Chinese-only except `sre-harness-and-ebpf.md`. The plan: English README is the
entry (done), keep the Chinese handbooks as the deep reference (done, `README.zh-CN.md` retained),
and translate per-page docs only when a page's English UI lands. Do not translate and refactor the
same page in one change.

### 3.4 Dependency hygiene

- `requirements.lock` is generated with uv; regenerate with the command in its header when
  `requirements.txt` changes. Note: at baseline, installing the lock needed a current pip
  (the bundled pip 23.0.1 mishandles the hashed lock); CI installs the latest pip first and local
  developers should run `make venv`, which upgrades pip before installing.
- Ruff runs in CI as a **non-blocking** baseline (`E4/E7/E9/F`, line length 120). Tighten per
  module as extractions land; when the count reaches zero for a module, move it out of
  `continue-on-error`.

## 4. Target tree after the decomposition

```text
backend/app/
  api/
    app_factory.py            FastAPI assembly, static files, SPA fallback
    features/                 one router per feature (system, sre_run, inspection, incidents, ...)
    schemas/                  request/response models, versioned
  services/                   orchestration and domain services, one concern per module
    state.py                  shared runtime state behind one context object
  adapters/<domain>/          read-only providers per vendor domain
  domain/                     pure domain logic (slo, risk, verification semantics)
  kernel/                     stable ports and scale profiles
agents/                       model clients, prompts, planning graphs (no credentials that mutate)
mcp_servers/                  typed Kubernetes tool boundary
plugins/<domain>-*/           out-of-tree plugins, one repo-style directory each
frontend/modern/src/          feature-first console split (section 3.2)
tests/                        unit + contract (default), tests/e2e (real cluster, explicit)
```

## 5. Milestones

| Phase | Work | Exit criteria |
|---|---|---|
| 0 (done at baseline) | OpsForge rename, EN entry docs, pyproject/Makefile, pytest+ruff in CI, assets | tests green, `make verify` green, zero brand leftovers |
| 1 | State context object; health + incidents + dashboard routes extracted | application.py under ~16k lines, monkeypatch compat intact |
| 2 | Skills runtime + inspection extracted | application.py under ~10k lines |
| 3 | Ops execution engine extracted verb by verb | application.py is only app assembly (under 1k lines) |
| 4 | Console feature split + i18n scaffolding | no source file over 2,000 lines |
| 5 | Kernel ports get PostgreSQL/Redis implementations behind the same ports | readiness page reports distributed-ready |

Phase numbering is a dependency order, not a calendar. Each phase keeps the release contract:
same image targets, same health endpoints, same approval chain, additive-only v1 contracts.
