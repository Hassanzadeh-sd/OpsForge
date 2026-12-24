---
name: disk-full
description: 'Investigate a full filesystem or inode exhaustion on a Linux host and
  prepare a safe recovery plan. Use when signals include: No space left on device,
  ENOSPC, disk usage above threshold, inode exhaustion, writes failing on a mount,
  df shows 100%.'
---

# Disk Full Recovery

## Objective

Investigate a full filesystem or inode exhaustion on a Linux host and prepare a safe recovery plan.

## Trigger Signals

- No space left on device
- ENOSPC
- disk usage above threshold
- inode exhaustion
- writes failing on a mount
- df shows 100%

## Required Evidence

Collect and validate these evidence classes before proposing a change:

- disk
- journal
- largest_files
- recent_changes

## Workflow

1. Read filesystem usage and inode usage per mount from the host agent disk evidence.
2. Identify the busiest mount and confirm whether space or inodes are exhausted.
3. Locate the largest directories and recently grown files; include deleted-but-open files held by running processes.
4. Check journal and log growth, core dumps, package caches and backup leftovers as likely causes.
5. Correlate with recent changes: new deployments, log rotation failures, backup jobs or database growth.
6. Map the chosen fix to one typed action from the host action catalog and preview its blast radius.
7. Wait for human approval, then verify with fresh disk evidence, not with the exit code.

## Mandatory Phase Workflow

1. **target_discovery (MUST)** — Resolve the exact target before scenario routing.
2. **diagnosis (MUST)** — Collect direct evidence and select one root-cause path.
3. **verification (MUST)** — Verify observable recovery after an approved change.

## Progressive Evidence Plan

1. **capacity** — disk. Stop/advance rule: no mount exceeds the configured threshold
2. **growth** — largest_files, journal. Stop/advance rule: the growing consumer is identified
3. **plan** — recent_changes (optional). Stop/advance rule: the change that caused growth is known

## Allowed Operations

Treat these as operation intents, not shell commands. Map them to the host agent's approved tools and permissions:

- host_vacuum_journal
- host_truncate_approved_log
- host_expand_volume

## Recovery Verification

Do not report success until the following observable conditions hold:

- disk_usage_below_threshold
- inode_usage_normal
- write_probe_ok

## Safety Contract

- Distinguish symptoms from root cause and cite the evidence supporting each conclusion.
- Preview the target, impact, diff, risk, and rollback before any mutation.
- Use the smallest reversible change and require human approval for production or high-risk actions.
- Evidence failure policy: Record a failed probe and continue with the remaining evidence channels; pause only when the target is absent or read authorization is unavailable.
- Completion contract: Report recovery only after the host agent re-reads disk usage and the busiest mount is below the threshold.
- Never invent credentials, storage paths, image tags, Secret values, or successful execution results.
- Roll back with: Journal vacuum and log truncation cannot be undone; volume growth is irreversible. Confirm retention and snapshot needs before approval.

## Host Integration

Read `references/ops-policy.yaml` when the host supports OpsForge structured evidence and action gates.
Imported scripts are not trusted automatically; use only scripts explicitly approved by the host platform.
