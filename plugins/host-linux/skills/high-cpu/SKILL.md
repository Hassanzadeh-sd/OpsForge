---
name: high-cpu
description: 'Investigate sustained high CPU or load average on a Linux host and attribute
  it to concrete processes. Use when signals include: CPU 100%, load average high,
  runaway process, server slow, steal time elevated, system time spike.'
---

# High CPU Load

## Objective

Investigate sustained high CPU or load average on a Linux host and attribute it to concrete processes.

## Trigger Signals

- CPU 100%
- load average high
- runaway process
- server slow
- steal time elevated
- system time spike

## Required Evidence

Collect and validate these evidence classes before proposing a change:

- cpu
- top_processes
- journal
- recent_changes

## Workflow

1. Read load average, instantaneous CPU percent and CPU count from the host agent.
2. Attribute load to user, system, iowait or steal time to separate workload pressure from host or neighbor noise.
3. Read the top processes snapshot and match it against known baseline consumers.
4. Check the journal window for recurring restarts, OOM events or error storms that drive the load.
5. Correlate with recent changes such as deployments, cron bursts or backup windows.
6. Propose one minimal typed action: throttle or restart the offending service, or scale resources; reboot is never the first proposal.
7. After the change, verify load and latency with fresh evidence over a stability window.

## Mandatory Phase Workflow

1. **target_discovery (MUST)** — Resolve the exact target before scenario routing.
2. **diagnosis (MUST)** — Collect direct evidence and select one root-cause path.
3. **verification (MUST)** — Verify observable recovery after an approved change.

## Progressive Evidence Plan

1. Load the cheapest direct evidence first, then expand only when it can distinguish remaining root-cause candidates.

## Allowed Operations

Treat these as operation intents, not shell commands. Map them to the host agent's approved tools and permissions:

- host_restart_service
- host_throttle_process

## Recovery Verification

Do not report success until the following observable conditions hold:

- cpu_below_threshold
- load_normal
- service_healthy

## Safety Contract

- Distinguish symptoms from root cause and cite the evidence supporting each conclusion.
- Preview the target, impact, diff, risk, and rollback before any mutation.
- Use the smallest reversible change and require human approval for production or high-risk actions.
- Evidence failure policy: Record a failed probe and continue with the remaining evidence channels; pause only when the target is absent or read authorization is unavailable.
- Completion contract: Report recovery only after the agent re-reads load and CPU and the stability window holds.
- Never invent credentials, storage paths, image tags, Secret values, or successful execution results.
- Roll back with: Restart restores the previous unit state; throttling is reverted by clearing the scheduling limit.

## Host Integration

Read `references/ops-policy.yaml` when the host supports OpsForge structured evidence and action gates.
Imported scripts are not trusted automatically; use only scripts explicitly approved by the host platform.
