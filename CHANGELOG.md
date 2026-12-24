# Changelog

All notable changes to OpsForge are documented here. The project follows
Keep a Changelog and semantic versioning for its own releases. Versions
before 0.1.0 track the upstream CISRE (Flawless) release line, so inherited
versions keep their upstream numbers.

## [Unreleased]

### Added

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

- Full rebrand from CISRE/Flawless to OpsForge across manifests, Helm chart,
  compose, scripts (OPSFORGE_ environment prefix), frontend, docs, tests and
  CI image names. Upstream attribution stays in LICENSE and NOTICE.
- CI runs pytest instead of unittest discovery.
- requirements.lock installs need a current pip; make venv upgrades pip
  before installing the hashed lock.
