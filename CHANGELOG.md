# Changelog

All notable changes to OpsForge are documented here. The project follows
Keep a Changelog and semantic versioning for its own releases. Versions
before 0.1.0 track the upstream CISRE (Flawless) release line, so inherited
versions keep their upstream numbers.

## [Unreleased]

### Added

- Full English console UI: navigation, pages, plan panel and the visible
  backend catalogs (domains, resource types, remediation actions) translated;
  console language is now English end to end.
- Lens-style theme: Kubernetes-blue accent, navy dark surfaces, cleaner
  contrast in both light and dark modes.
- Executable security guarantees (tests/test_security_invariants.py):
  redaction, approval chain, typed action catalog and recovery-proof rules
  asserted in CI, replacing documented-only rules.
- CI verifies requirements.lock is current by recompiling it with uv and
  diffing against the committed file.
- Roadmap response to the first independent engineering review, with adopted,
  rejected and planned items.
- Linux host integration, the first OpsForge domain plugin
  (plugins/host-linux): read-only host agent with CPU, memory, disk and
  inode, ZFS pool, SMART, systemd, journal, network and backup evidence,
  bearer token auth, fixed command whitelist and fail-closed collectors.
- Read-only Linux host adapter (backend/app/adapters/virtual_machine/
  linux_host.py): first in-process infrastructure adapter; hosts register
  from HOST_AGENTS_JSON at startup and pass endpoint validation that refuses
  loopback, private and reserved IP literals unless explicitly opted in.
- Five standard Agent Skills packages for hosts: disk-full, zfs-degraded,
  high-cpu, oom-killed and backup-failure, each mapped to the host action
  catalog with human approval required on every action.
- Host action catalog with twelve typed actions, all high-friction and
  approval-gated; nothing executes through the agent itself.
- Contract tests for the adapter, endpoint validation, skill packages,
  action catalog mapping and the agent's validators and auth.
- English project documents: README entry, roadmap, architecture and
  structure roadmap, code of conduct, changelog, PR template.
- Project tooling: pyproject.toml with ruff and pytest configuration, a
  Makefile, and CI updates (ruff non-blocking baseline, pytest).

### Changed

- Container base images standardized on Python 3.11 to match the lock file
  generation target (previously 3.13 images against a 3.11 lock).
- Fixed an upstream redaction bug: the credential-scrubbing regex used
  double-escaped classes and replacements inside raw strings, so passwords and
  tokens in evidence strings were only partially masked.
- Full rebrand from CISRE/Flawless to OpsForge across manifests, Helm chart,
  compose, scripts (OPSFORGE_ environment prefix), frontend, docs, tests and
  CI image names. Upstream attribution stays in LICENSE and NOTICE.
- CI runs pytest instead of unittest discovery.
- requirements.lock installs need a current pip; make venv upgrades pip
  before installing the hashed lock.
