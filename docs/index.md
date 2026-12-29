# OpsForge

**AI-Powered Infrastructure Operations** — understand infrastructure, find root causes, fix problems safely.

OpsForge connects risk discovery, evidence collection, root cause diagnosis, human approval, controlled change execution, recovery verification and operational learning into one auditable closed loop. The model investigates and proposes; a deterministic harness owns state, approvals, execution and recovery proof.

Under the hood: FastAPI control plane, React/TypeScript console, read-only infrastructure adapters, a plugin runtime with typed actions, and a recovery verifier that only closes an incident when fresh evidence from the real target satisfies the recovery contract.

> **Why this fork exists.** OpsForge is developed from CISRE (Flawless) 5.6.0 with a different center of gravity: a working Linux and ZFS investigation domain, an English-first console and guides, and a raised quality bar enforced in CI. The full story and a concrete difference table are in [Why we forked](WHY_FORK.md).

## Highlights

- **Kubernetes closed loop** — Rancher, kubeconfig or in-cluster ServiceAccount; inspection, diagnosis, dry run, approval, execution, readback, recovery verification.
- **Linux host investigator** — a read-only agent covering CPU, memory, disk and inodes, ZFS pools, SMART disk health, systemd, journal, network and backup timers.
- **Skills** — structured runbooks (symptoms, evidence, allowed actions, recovery criteria, rollback) in the standard Agent Skills format, importable from the UI.
- **Safety model** — typed actions, blast-radius policy, human approval, audit trail and post-change verification on every mutation path.

## Quick start

```bash
git clone https://github.com/Hassanzadeh-sd/OpsForge.git
cd OpsForge
./scripts/quickstart.sh        # Docker when available, native otherwise
```

Open the console on `http://127.0.0.1:8080` and sign in with the credentials you configured. Full walkthroughs live in the [Linux host agent manual](HOST_LINUX_MANUAL.md).

## Connecting an assistant

Any OpenAI-compatible endpoint works: DeepSeek, Gemini and Groq free tiers, OpenRouter, or a local Ollama.

```bash
LLM_API_BASE=https://api.deepseek.com/v1
LLM_API_KEY=your-key  # sanitization-allow: placeholder
LLM_MODEL=deepseek-chat
```

Without a model endpoint the platform still runs: evidence collection, skill matching, verification and every read-only workflow are deterministic. The model adds root-cause narratives and plan generation on top. Nothing is executed against a cluster until you connect one and approve a plan.

## Testing your deployment

After the console is up, sign in and check three things: the Skill library shows the built-in ops skills, Full-stack resources lists any connected hosts after discovery, and SRE Run answers with real evidence from the host agent. For development checks, `make verify` runs lint, byte-compile, the test suite and the console build.

## Where to go next

- [Linux host agent manual](HOST_LINUX_MANUAL.md) — install the agent, connect it, collect evidence, verify recovery.
- [Architecture and structure roadmap](ARCHITECTURE.md) — how the codebase is organized and where it is going.
- [Roadmap](ROADMAP.md) — milestones from Linux/ZFS to monitoring, Proxmox and the Ansible-backed executor.
- [User and deployment guide](USER_DEPLOYMENT_GUIDE.md) — deployment, operations and the rest of the handbook set.

## License

PolyForm Noncommercial License 1.0.0, inherited from upstream CISRE (Flawless). Free for personal, research and internal business use; commercial redistribution needs written permission from the maintainers.
