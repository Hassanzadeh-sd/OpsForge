---
name: zfs-degraded
description: 'Investigate a degraded or faulted ZFS pool with device, SMART and kernel
  log evidence before any change. Use when signals include: zpool degraded, zpool
  status shows errors, DEGRADED or FAULTED pool state, checksum errors increasing,
  device missing from vdev, resilver stuck.'
---

# ZFS Degraded Pool

## Objective

Investigate a degraded or faulted ZFS pool with device, SMART and kernel log evidence before any change.

## Trigger Signals

- zpool degraded
- zpool status shows errors
- DEGRADED or FAULTED pool state
- checksum errors increasing
- device missing from vdev
- resilver stuck

## Required Evidence

Collect and validate these evidence classes before proposing a change:

- zfs
- smart
- dmesg_disk_errors
- vdev_topology

## Workflow

1. Read zpool status and zpool list from the host agent and identify the failing vdev or device.
2. Read SMART health for every device in the pool and record which devices fail or show errors.
3. Read kernel disk errors (journal and dmesg channel) for the same time window.
4. Classify the fault: a single dead device with redundancy intact, multiple failures, or a transient cabling or controller issue.
5. Decide the minimal action: replace the device, clear transient errors after SMART passes, or offline a flapping device.
6. Confirm pool redundancy and the resilver plan with a human before any typed action runs.
7. After the change, verify pool ONLINE state and stable checksums with fresh evidence.

## Mandatory Phase Workflow

1. **target_discovery (MUST)** — Resolve the exact target before scenario routing.
2. **diagnosis (MUST)** — Collect direct evidence and select one root-cause path.
3. **verification (MUST)** — Verify observable recovery after an approved change.

## Progressive Evidence Plan

1. **pool** — zfs. Stop/advance rule: every pool reports ONLINE
2. **devices** — smart, dmesg_disk_errors. Stop/advance rule: the failing device is identified
3. **plan** — vdev_topology (optional). Stop/advance rule: redundancy impact is understood

## Allowed Operations

Treat these as operation intents, not shell commands. Map them to the host agent's approved tools and permissions:

- host_replace_device
- host_clear_zpool_errors
- host_offline_device

## Recovery Verification

Do not report success until the following observable conditions hold:

- zpool_state_online
- checksum_errors_stable
- resilver_complete

## Safety Contract

- Distinguish symptoms from root cause and cite the evidence supporting each conclusion.
- Preview the target, impact, diff, risk, and rollback before any mutation.
- Use the smallest reversible change and require human approval for production or high-risk actions.
- Evidence failure policy: Record a failed probe and continue with the remaining evidence channels; pause only when the target is absent or read authorization is unavailable.
- Completion contract: Never claim recovery from an exit code; recovery is proven when zpool status re-read by the agent shows ONLINE pools and stable checksum counters.
- Never invent credentials, storage paths, image tags, Secret values, or successful execution results.
- Roll back with: Device replacement follows the physical runbook and cannot be rolled back by the platform; capture zpool status before every change.

## Host Integration

Read `references/ops-policy.yaml` when the host supports OpsForge structured evidence and action gates.
Imported scripts are not trusted automatically; use only scripts explicitly approved by the host platform.
