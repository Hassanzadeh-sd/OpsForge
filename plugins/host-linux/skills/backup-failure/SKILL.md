---
name: backup-failure
description: 'Investigate failed or stale backups on a Linux host and restore a verified
  backup path without hiding data loss. Use when signals include: backup job failed,
  PBS backup error, snapshot failed, backup job missed its window, restore test failed,
  backup target full.'
---

# Backup Failure

## Objective

Investigate failed or stale backups on a Linux host and restore a verified backup path without hiding data loss.

## Trigger Signals

- backup job failed
- PBS backup error
- snapshot failed
- backup job missed its window
- restore test failed
- backup target full

## Required Evidence

Collect and validate these evidence classes before proposing a change:

- backup
- disk
- journal
- backup_logs

## Workflow

1. Read backup job status from the host agent: timer lines, declared jobs and failed jobs.
2. Read the backup log evidence for the failing job and capture the first real error, not the summary line.
3. Check backup target capacity and mount health; a full or offline target is the most common cause.
4. Check the journal window for permission, network or lock errors at the backup time.
5. Decide the minimal action: rerun the job, fix permissions, or expand backup storage; never disable the job to make the alert disappear.
6. Confirm with a human, run one typed action, then rerun or wait for the next scheduled run.
7. Close the incident only after a successful run or a successful restore test with fresh evidence.

## Mandatory Phase Workflow

1. **target_discovery (MUST)** — Resolve the exact target before scenario routing.
2. **diagnosis (MUST)** — Collect direct evidence and select one root-cause path.
3. **verification (MUST)** — Verify observable recovery after an approved change.

## Progressive Evidence Plan

1. Load the cheapest direct evidence first, then expand only when it can distinguish remaining root-cause candidates.

## Allowed Operations

Treat these as operation intents, not shell commands. Map them to the host agent's approved tools and permissions:

- host_rerun_backup
- host_fix_permissions
- host_expand_backup_storage

## Recovery Verification

Do not report success until the following observable conditions hold:

- backup_job_success
- restore_test_passed
- retention_compliant

## Safety Contract

- Distinguish symptoms from root cause and cite the evidence supporting each conclusion.
- Preview the target, impact, diff, risk, and rollback before any mutation.
- Use the smallest reversible change and require human approval for production or high-risk actions.
- Evidence failure policy: Record a failed probe and continue with the remaining evidence channels; pause only when the target is absent or read authorization is unavailable.
- Completion contract: Do not report recovery until a fresh backup run or restore test passes; the age of the last good backup is part of the report.
- Never invent credentials, storage paths, image tags, Secret values, or successful execution results.
- Roll back with: Reruns append to the backup log; permission changes restore the recorded ownership and mode.

## Host Integration

Read `references/ops-policy.yaml` when the host supports OpsForge structured evidence and action gates.
Imported scripts are not trusted automatically; use only scripts explicitly approved by the host platform.
