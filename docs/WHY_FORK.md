# Why we forked: from CISRE to OpsForge

OpsForge began as a fork of [CISRE (originally named Flawless)](https://github.com/William-Lu-stack/Flawless) 5.6.0, an ambitious AI-ops platform built around a genuinely good idea: the model investigates and proposes, while a deterministic harness owns state, approvals, execution and recovery proof. This page explains why we forked instead of contributing upstream, exactly what differs, and what we deliberately kept unchanged.

## The short version

We forked because we wanted a different product center of gravity, an English-first identity, and a raised quality bar — and the upstream architecture made all three achievable without rewriting anything.

- **Different first domain.** Upstream centers on Kubernetes enterprise operations and lists databases, VMs, storage, middleware, cloud and network as "extension contracts ready" placeholders. Our first priority was a *working* Linux and ZFS investigation domain — the fork ships it as a real integration, not a contract.
- **English-first.** The upstream UI, manuals and architecture documents were Chinese-first. OpsForge is English-first across the console, guides and this site.
- **An independent identity and version line.** One brand (OpsForge), one version (1.0.0.0), one public documentation site — so users always know which product they are running.
- **A higher quality bar, enforced in CI.** Security invariants expressed as tests, pip-audit on a hash-pinned lock, Trivy gates on both images, a public sanitization gate with documented exemptions, and 301 tests.

## What is different in OpsForge

| Area | Upstream CISRE 5.6.0 | OpsForge |
|---|---|---|
| Linux hosts | Extension contract placeholder | Working read-only host agent plus five ops skills (this fork's flagship) |
| Language | Chinese-first UI and manuals | Fully English console, catalogs and guides |
| Login | Browser basic-auth popup | Styled sign-in screen with server-issued session tokens and sign out |
| Versioning | Upstream line (5.6.0) | Independent line starting at 1.0.0.0 |
| Dependency security | Hash-pinned lock, no audit gate | pip-audit in CI, constraints raised to fix versions, documented suppression for unfixed advisories |
| Image security | Trivy report step | Trivy gate plus `apk upgrade` in the frontend runtime so fixable CVEs do not accumulate |
| Sanitization gate | Regex-based, no exemptions | Same patterns plus a documented inline `sanitization-allow` marker for test fixtures |
| Tests | 275 regressions | 301 regressions, including executable security invariants |
| Public docs | Repository documents only | MkDocs Material site on GitHub Pages |
| Console branding | CISRE | OpsForge, Kubernetes-blue theme, English end to end |

## What we deliberately kept unchanged

Forking was not a rewrite. The parts that make the platform trustworthy came over intact:

- **The approval chain.** Typed action → policy and blast radius → human approval → executor → same-target read-back → recovery verifier → record. Nothing in the fork bypasses it, and the new security-invariant tests now enforce that in CI.
- **The kernel ports.** Event journal, lease, job queue and snapshot store stay behind stable contracts; single-machine implementations remain swappable for distributed ones.
- **The plugin conventions.** Everything is a plugin; providers, skills, typed actions, contract tests and manifests are still the way new domains land. Our Linux host integration followed exactly these conventions.
- **The adapter contracts.** Database, VM, storage, middleware, cloud and network domains remain read-only adapter surfaces with typed action executors.
- **The skill standard.** Skills are still Agent Skills packages with evidence, allowed actions, recovery criteria and rollback, importable and portable.
- **The license.** PolyForm Noncommercial 1.0.0, inherited with full attribution to CISRE contributors in LICENSE and NOTICE.

## Why not contribute upstream instead

We respect the original authors, and fixes that are genuinely upstream-shaped (a dependency bump, a lint cleanup) are written so they could be offered back. But a fork was the right call for three reasons:

1. **Different goals need a different roadmap.** Upstream prioritizes Kubernetes enterprise depth; we prioritize Linux and ZFS investigation, English reach and packaging. Those roadmaps would constantly compete.
2. **Independent release cadence.** OpsForge ships its own 1.0.0.0 line, its own security gates and its own dependency policy without coordinating every change.
3. **An identity users can find.** One name, one documentation site, one version scheme — instead of a renamed fork inside someone else's project namespace.

## The relationship going forward

The fork carries full attribution: LICENSE and NOTICE credit CISRE Contributors, and the PolyForm Noncommercial 1.0.0 license is inherited unchanged. Where upstream fixes are useful, we cherry-pick them. Where OpsForge improvements are upstream-shaped, they are written so they could be offered back. See [ROADMAP.md](ROADMAP.md) for where the fork is heading next, and [ARCHITECTURE.md](ARCHITECTURE.md) for how the codebase is organized.
