---
name: oom-killed
description: 'Investigate an out-of-memory kill on a Linux host, attribute memory
  to consumers and prepare a safe fix. Use when signals include: OOM killer invoked,
  out of memory, Killed process in journal, memory pressure alerts, swap exhausted,
  service dies silently.'
---

# OOM Killed Process

## Objective

Investigate an out-of-memory kill on a Linux host, attribute memory to consumers and prepare a safe fix.

## Trigger Signals

- OOM killer invoked
- out of memory
- Killed process in journal
- memory pressure alerts
- swap exhausted
- service dies silently

## Required Evidence

Collect and validate these evidence classes before proposing a change:

- memory
- journal
- top_processes
- service_status

## Workflow

1. Confirm the OOM kill from the journal window: victim process, cgroup and requested memory.
2. Read current memory and swap usage and check whether pressure is sustained or a spike.
3. Attribute memory to consumers with the top processes snapshot and compare against the service baseline.
4. Check whether the unit has a memory limit that the workload outgrew, or whether total host memory is short.
5. Decide the minimal action: restart the affected service, raise its memory limit within host headroom, or tune swap.
6. Confirm host headroom with a human before granting more memory; never trade an OOM for a host-wide freeze.
7. After the change, verify memory stability and absence of new OOM events over a stability window.

## Mandatory Phase Workflow

1. **target_discovery (MUST)** — Resolve the exact target before scenario routing.
2. **diagnosis (MUST)** — Collect direct evidence and select one root-cause path.
3. **verification (MUST)** — Verify observable recovery after an approved change.

## Progressive Evidence Plan

1. Load the cheapest direct evidence first, then expand only when it can distinguish remaining root-cause candidates.

## Allowed Operations

Treat these as operation intents, not shell commands. Map them to the host agent's approved tools and permissions:

- host_restart_service
- host_increase_memory_limit

## Recovery Verification

Do not report success until the following observable conditions hold:

- memory_stable
- service_healthy
- no_oom_recurrence

## Safety Contract

- Distinguish symptoms from root cause and cite the evidence supporting each conclusion.
- Preview the target, impact, diff, risk, and rollback before any mutation.
- Use the smallest reversible change and require human approval for production or high-risk actions.
- Evidence failure policy: Record a failed probe and continue with the remaining evidence channels; pause only when the target is absent or read authorization is unavailable.
- Completion contract: Recovery requires fresh memory evidence, a healthy service state and no new OOM journal entries in the stability window.
- Never invent credentials, storage paths, image tags, Secret values, or successful execution results.
- Roll back with: Revert the memory limit to its recorded value; restart restores the previous unit state.

## Host Integration

Read `references/ops-policy.yaml` when the host supports OpsForge structured evidence and action gates.
Imported scripts are not trusted automatically; use only scripts explicitly approved by the host platform.
