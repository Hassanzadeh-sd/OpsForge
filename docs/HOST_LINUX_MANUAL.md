# OpsForge Linux Host Manual

A hands-on guide for the `host-linux` plugin: install the read-only host agent,
connect it to the OpsForge control plane, collect evidence, verify recovery and
run investigations. Every sample in this manual is real output captured on
2026-12-24 from a laptop (`cloudzy`, Debian 12) and a server (`ops-forge`,
Ubuntu 24.04, 2 GB RAM VPS).

```
┌─────────────────────────┐        ┌──────────────────────────┐
│ OpsForge control plane  │  HTTP  │ ops-forge (Ubuntu 24.04) │
│ FastAPI + console       │──────▶ │ opsforge-host-agent      │
│ backend/app/adapters/   │ token  │ :9117 read-only          │
│   virtual_machine/      │        │ df, zpool, smartctl,     │
│   linux_host.py         │        │ systemctl, journalctl    │
└─────────────────────────┘        └──────────────────────────┘
```

The agent only ever reads. Approved changes never run through the agent; they
go through the OpsJob approval chain and your external executor (for example
Ansible, planned in the roadmap).

## 1. Prerequisites

- A Linux host you control (root or sudo): Debian 12+ or Ubuntu 22.04+ tested.
- Python 3.11 or newer on the host (the agent needs only `fastapi` and
  `uvicorn`; the install step below creates a venv and installs them).
- For the control plane side: the OpsForge checkout with a working venv
  (`make venv`), or any deployment from `scripts/quickstart.sh`.
- 1 GB of free disk on the host is plenty (the agent is one file plus a venv).

Optional collectors: install `zfsutils-linux` and `smartmontools` on the host
if you want ZFS pool and SMART evidence. Without them the agent reports an
honest collection error instead of pretending:

```json
{"type": "zfs", "error": "zpool not installed on this host"}
```

## 2. Install the agent on a server

One file plus one venv plus one systemd unit. Run on your workstation, with
`SERVER=your.server.example`:

```bash
SERVER=your.server.example
REPO=/path/to/OpsForge

ssh root@$SERVER 'mkdir -p /opt/opsforge-host-agent /etc/opsforge
  python3 -m venv /opt/opsforge-host-agent/venv 2>/dev/null \
    || { apt-get update && apt-get install -y python3.12-venv; \
         python3 -m venv /opt/opsforge-host-agent/venv; }
  /opt/opsforge-host-agent/venv/bin/pip install fastapi "uvicorn[standard]"'

scp $REPO/plugins/host-linux/provider/host_agent.py \
  root@$SERVER:/opt/opsforge-host-agent/host_agent.py
scp $REPO/plugins/host-linux/deploy/opsforge-host-agent.service \
  root@$SERVER:/etc/systemd/system/opsforge-host-agent.service
```

Create `/etc/opsforge/host-agent.env` on the server. Generate a real token,
never reuse the demo one:

```bash
ssh root@$SERVER 'umask 077
  cat > /etc/opsforge/host-agent.env <<EOF
HOST_AGENT_TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
HOST_AGENT_RESOURCE_ID=ops-forge
HOST_AGENT_DISPLAY_NAME=ops-forge
HOST_AGENT_ENVIRONMENT=prod
HOST_AGENT_LABELS_JSON={"role":"ops","provider":"cloudzy-vps"}
EOF'
```

The unit binds `0.0.0.0:9117` and hardens the process (NoNewPrivileges,
ProtectSystem=strict, MemoryDenyWriteExecute). For anything beyond a test,
put TLS in front (reverse proxy or tunnel) and restrict the port with a
firewall to the control plane's address. Then start:

```bash
ssh root@$SERVER 'systemctl daemon-reload
  systemctl enable --now opsforge-host-agent
  systemctl is-active opsforge-host-agent'
```

Real output from the ops-forge deployment:

```text
service: active
health: {"status":"ok","agent_version":"1.0.0"}
```

### Running the console itself on the server

The ops-forge test box also runs the full console as a second service
(`opsforge-console`, `scripts/run_local_stack.py` under `/opt/opsforge/app`
with the built console in `frontend/dist`). Two practical notes from that
deployment: give the box swap before installing the Python lock (the imports
need headroom on a small VPS), and do not assume port 8080 is reachable. On
ops-forge, port 8080 was blocked somewhere in the network path while 80, 443
and 9117 were fine, so the console runs on port 80 and the UI is simply at
`http://<server>/` with basic auth (`admin`, password in
`/opt/opsforge/console.env`). Anything beyond a test box needs TLS in front;
basic auth over plain HTTP sends the password unencrypted.

Auth fails closed out of the box: `POST /discover` returns `401` without a
token and `200` with it. Only `/health` is open, as a liveness probe.

### Developer mode (localhost, no systemd)

For testing on your own machine:

```bash
cd plugins/host-linux/provider
HOST_AGENT_TOKEN=local-demo-token \
  python -m uvicorn host_agent:create_app --factory --host 127.0.0.1 --port 9117
```

`HOST_AGENT_INSECURE_LOCAL=true` disables the token check for localhost
experiments; never combine it with a non-loopback bind.

## 3. Connect the control plane

Set these before starting the stack (`make run`, `scripts/quickstart.sh`, or
your Kubernetes ConfigMap):

```bash
# One JSON entry per host; tokens come from env vars, never inline.
HOST_AGENTS_JSON='[{"id":"ops-forge","url":"http://172.86.118.212:9117","token_env":"HOST_AGENT_TOKEN_FORGE","name":"ops-forge server"}]'
HOST_AGENT_TOKEN_FORGE=<the token from /etc/opsforge/host-agent.env>

# Hosts on private networks (LAN, RFC1918, loopback) need this opt-in once:
OPSFORGE_ALLOW_PRIVATE_AGENTS=true
```

Endpoint validation refuses loopback, private and reserved IP literals
without the opt-in, and always refuses credentials embedded in URLs.

To use the admin APIs from this manual (discovery writes, skill import), give
the console an admin user:

```bash
CONSOLE_ADMIN_MODE=true
CONSOLE_BASIC_AUTH_USERNAME=demo
CONSOLE_BASIC_AUTH_PASSWORD=demo-pass # sanitization-allow: documentation example
CONSOLE_ADMIN_USERS=demo
```

On startup the control plane registers one read-only adapter per host. The
log line looks like this (real output with two hosts connected):

```text
OpsForge host adapters registered: linux-host-cloudzy, linux-host-ops-forge
```

## 4. Use it: discovery, evidence, verification

### 4.1 Discover the host

```bash
curl -s -X POST http://127.0.0.1:8080/api/infrastructure/discover \
  -u demo:demo-pass -H 'Content-Type: application/json' \ # sanitization-allow: documentation example
  -d '{"adapter_id":"linux-host-ops-forge","account_ref":"demo","persist":true}'
```

Real response (trimmed):

```json
{
  "status": "ok",
  "adapter_mode": "in_process_read_only",
  "resource_count": 1,
  "resources": [{
    "id": "ops-forge",
    "name": "ops-forge",
    "type": "virtual_machine",
    "subtype": "linux",
    "labels": {"kernel": "6.8.0-106-generic", "os": "Ubuntu 24.04.4 LTS",
               "agent_version": "1.0.0", "role": "ops"}
  }],
  "persisted": {"status": "synced", "accepted": 1, "total": 1}
}
```

The host now also appears in the full-stack inventory
(`GET /api/infrastructure/providers`, section `adapter_sdk`), and the
console's "Full-stack resources" page lists it.

### 4.2 Collect evidence

Evidence is a read: `POST /evidence` on the agent, or through any client.
Real output from ops-forge, minutes after a package install had hammered its
2 GB of RAM:

```text
health: degraded
  - cpu_load = ok          | load1=0.02 over 1 CPUs
  - memory_pressure = degraded | used 93.7% of RAM
  - disk_capacity = ok     | busiest filesystem at 8.0%
  - systemd_units = ok     | no failed units
  - journal_errors = ok    | 1 error-level entries in -2h
  - interfaces = unknown   | lo, enp1s0
  - backup_status = unknown | 0 backup timer line(s) observed
  ! error: zfs : zpool not installed on this host
  ! error: smart : smartctl not installed on this host
```

The same agent on the Debian laptop found a different true story: the root
filesystem at `100%` (`disk_capacity = critical`), which matches reality on
that machine. Collection errors are data, not failures: a missing `zpool`
binary is reported as an error entry and never silently skipped.

The metrics are instantaneous snapshots. A single reading is evidence, not a
trend; verification is where stability windows matter.

### 4.3 Verify recovery criteria

`POST /verify` re-reads fresh evidence and evaluates each declared criterion.
Real output from ops-forge:

```json
{
  "recovered": true,
  "status": "completed",
  "checks": [
    {"criterion": "memory_stable", "passed": true, "detail": "RAM used 18.3% (threshold 88%)"},
    {"criterion": "disk_usage_below_threshold", "passed": true, "detail": "max disk usage 8.0% (threshold 85%)"},
    {"criterion": "service_healthy", "passed": true, "detail": "failed units: none"}
  ],
  "message": "all evaluated criteria hold on fresh evidence"
}
```

And a real failing case from the laptop (`recovered: false`):

```json
{"criterion": "disk_usage_below_threshold", "passed": false,
 "detail": "max disk usage 100.0% (threshold 85%)"}
```

A criterion the agent cannot evaluate comes back with `passed: null`, which
keeps the incident open instead of faking success. Supported criteria:
`disk_usage_below_threshold`, `inode_usage_normal`, `memory_stable`,
`zpool_state_online`, `checksum_errors_stable`, `service_healthy`,
`journal_clean`, `backup_timer_recent`.

## 5. Skills: import and match

The five host skills ship in `plugins/host-linux/skills/` in standard Agent
Skills format. Zip one directory per skill (top-level folder inside the zip)
and import through the admin API; real results:

```text
disk-full        -> ok
zfs-degraded     -> ok
high-cpu         -> ok
oom-killed       -> ok
backup-failure   -> ok
```

They appear in the Skill library (and survive control plane restarts, since
the registry writes them to its skill root). Matching is deterministic and
works without any LLM. Use the `question` field; real output:

```bash
curl -s -X POST http://127.0.0.1:8080/api/ops/skills/match -u demo:demo-pass \
  -H 'Content-Type: application/json' \
  -d '{"question":"zpool status shows DEGRADED pool state with checksum errors and one device missing from vdev, smart says disk FAILED"}'
```

```text
0.46 zfs-degraded
0.45 disk-full
0.29 skill-topology-data-modeling
0.27 skill-observability-collector-recovery
0.25 backup-failure
```

One honest import behavior to know: imported skills keep their symptoms,
steps and criteria, but the platform strips `allowed_actions` it does not
recognize and records them under `unsupported_actions`
(`host_replace_device`, and the rest, in our case). That is deliberate: an
imported skill cannot grant itself execution rights. The actions activate
for real remediation once the approved executor plugin registers the host
action catalog (roadmap milestone 5). Investigation and verification work
today without it.

## 6. SRE Run with a model

The evidence flow above needs no LLM. For full narration (root cause
hypotheses, remediation plans in natural language), point the platform at any
OpenAI-compatible endpoint, local Ollama included:

```bash
LLM_API_BASE=http://your-llm:11434/v1
LLM_MODEL=qwen2.5:7b
```

Then in the console: SRE Run, pick the host resource, and describe the
incident the way you would to a colleague, for example: "ops-forge felt
sluggish after the last apt upgrade; check memory and tell me what was
running". The pipeline collects agent evidence first, matches skills, then
lets the model reason over that evidence. The model proposes plans; nothing
executes without your approval.

## 7. Safe remediation path

Every host action lives in `plugins/host-linux/action-catalog.yaml`
(`host_expand_volume`, `host_replace_device`, `host_vacuum_journal`, ...),
each with `requiresHumanApproval: true`, required evidence, a rollback note
and verify criteria. Today the catalog is declarative: actions reach a real
executor through `INFRASTRUCTURE_ACTION_WEBHOOK_URL` (your Ansible runner or
equivalent). The roadmap milestone 5 deliverable is an approved executor
plugin that maps these action ids to reviewed playbooks.

## 8. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Agent `401` from the control plane | Token mismatch. Compare `token_env` in `HOST_AGENTS_JSON` with the env file on the host; the control plane reads its own environment, not the host's. |
| `admin_required` on discover or skill import | Those are admin routes. Set `CONSOLE_ADMIN_MODE=true` plus basic auth as in section 3. |
| `host agent endpoint is a refused address` | The URL is a loopback/private/reserved IP literal and `OPSFORGE_ALLOW_PRIVATE_AGENTS` is not `true`. |
| Registration line missing from the log | `HOST_AGENTS_JSON` is invalid JSON; the startup logs a skip line instead of crashing. |
| `journal_errors` always 0 | The agent user cannot read the system journal (Debian/Ubuntu default). Run the agent as root, or add it to the `adm` group (`usermod -aG adm opsforge-agent`). |
| Match always returns the same skills | The match API field is `question`, not `description`. |
| Imported skills show empty actions | Expected today, see section 5. |
| `systemctl` shows odd failed units | `systemctl list-units --state=failed` includes user-session noise on some systems; the collector counts only `.service` lines. |

## 9. Files

```text
plugins/host-linux/
├── README.md                          plugin overview (shorter than this manual)
├── manifest.yaml                      HarnessPlugin manifest (remote, read-only)
├── action-catalog.yaml                12 typed host actions, all approval-gated
├── provider/host_agent.py             the agent service
├── deploy/opsforge-host-agent.service systemd unit
└── skills/                            disk-full, zfs-degraded, high-cpu,
                                      oom-killed, backup-failure
backend/app/adapters/virtual_machine/linux_host.py   in-process adapter
tests/test_host_linux_plugin.py                      contract tests (16 tests)
```
