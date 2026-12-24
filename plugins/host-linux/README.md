# OpsForge Host Linux Plugin

The first OpsForge domain integration: a read-only evidence agent for Linux
machines with CPU, memory, disk and inode, ZFS pool, SMART disk health,
systemd, journal and backup coverage. This is the engine behind the first MVP
use case, "Investigate why my ZFS pool is degraded", and behind the
disk-full, zfs-degraded, high-cpu, oom-killed and backup-failure skills in
`skills/`.

For a complete walkthrough with real captured samples (installing on a
server, connecting the control plane, evidence, verification, skill import
and matching), read [docs/HOST_LINUX_MANUAL.md](../../docs/HOST_LINUX_MANUAL.md).

## Layout

```text
host-linux/
├── manifest.yaml          HarnessPlugin manifest (remote runtime, read-only)
├── action-catalog.yaml    typed host actions; every one needs human approval
├── provider/host_agent.py the agent service that runs on each Linux host
├── deploy/opsforge-host-agent.service  systemd unit
├── skills/                five ops skills in standard SKILL.md package format
└── README.md
```

The agent is the only component that runs on your machines. The control plane
connects to it through the in-process adapter
(`backend/app/adapters/virtual_machine/linux_host.py`), which speaks the same
v1 Resource, Evidence and Verification contracts as every other OpsForge
adapter. Approved remediation never runs through the agent: it always goes
through the OpsJob approval chain and your external action webhook (for
example an Ansible runner).

## Install the agent on a host

```bash
sudo useradd --system --home /var/lib/opsforge-agent --shell /usr/sbin/nologin opsforge-agent || true
sudo mkdir -p /opt/opsforge-host-agent /etc/opsforge
sudo cp plugins/host-linux/provider/host_agent.py /opt/opsforge-host-agent/
sudo cp plugins/host-linux/deploy/opsforge-host-agent.service /etc/systemd/system/

# /etc/opsforge/host-agent.env
# HOST_AGENT_TOKEN=<generate with: python3 -c "import secrets; print(secrets.token_urlsafe(32))">
# HOST_AGENT_RESOURCE_ID=db-host-1
# HOST_AGENT_DISPLAY_NAME=Database host 1
# HOST_AGENT_LABELS_JSON={"env":"prod","role":"db"}
# HOST_AGENT_DISK_THRESHOLD=85
# Optional: declare backup jobs so backup-failure evidence is real data:
# HOST_AGENT_BACKUP_JOBS_JSON=[{"name":"pbs-nightly","last_status":"ok"}]

sudo systemctl daemon-reload
sudo systemctl enable --now opsforge-host-agent
curl -s -H "Authorization: Bearer $HOST_AGENT_TOKEN" http://127.0.0.1:9117/health
```

The unit binds to 127.0.0.1 by default. Terminate it with TLS in front
(reverse proxy or tunnel) when the control plane is not on the same host, or
bind it to the management network only. The agent needs no privileges: it
reads `/proc`, `/sys` and runs a fixed whitelist of read-only commands
(`df`, `lsblk`, `zpool`, `smartctl`, `systemctl`, `journalctl`, `ip`).

## Connect it to the control plane

Set this in the OpsForge control plane environment (single host shown):

```bash
OPSFORGE_ALLOW_PRIVATE_AGENTS=true   # agents live on private networks; opt in once
HOST_AGENTS_JSON='[{"id":"db-host-1","url":"https://db-host-1.internal:9117","token_env":"HOST_AGENT_TOKEN_DB1","name":"Database host 1"}]'
HOST_AGENT_TOKEN_DB1=<the token from that host>
```

On startup the control plane registers one read-only adapter per entry and
they appear immediately in the full-stack inventory and the adapter SDK
payload (`GET /api/infrastructure/providers` shows them under
`adapter_sdk.in_process_adapters`). Endpoint validation refuses loopback,
private and reserved IP literals unless the opt-in flag is set, and refuses
credentials embedded in URLs.

## What the agent can and cannot do

Can: discover the host, collect fresh evidence (CPU load, memory and swap,
filesystem and inode usage, ZFS pool health, SMART health per disk, failed
systemd units and backup timers, error-level journal entries, interfaces),
and re-evaluate declared recovery criteria against fresh evidence.

Cannot: execute any change, run shell snippets, read caller-supplied file
paths, or answer without a valid bearer token. Collector failures are
reported as `errors` entries and surface as evidence collection errors; they
are never substituted with fabricated data, and a missed criterion keeps the
incident open.

## Skills

The five packages under `skills/` are standard Agent Skills format
(`SKILL.md` + `references/ops-policy.yaml` + `agents/openai.yaml`), so they
can be imported from the Skill library UI, exported as ZIP and reused by any
Agent Skills compatible runtime. Every action referenced by a skill exists in
`action-catalog.yaml` and every action requires human approval; a test in
`tests/test_host_linux_plugin.py` enforces that mapping so the skill library
and the action catalog cannot drift apart.

## Contract tests

`tests/test_host_linux_plugin.py` covers endpoint validation, the adapter
contract mapping, registration from `HOST_AGENTS_JSON`, fail-closed behavior
on agent errors, skill package parsing, the action catalog mapping and the
agent's parameter validators and authentication. Run them with
`python -m pytest tests/test_host_linux_plugin.py`.
