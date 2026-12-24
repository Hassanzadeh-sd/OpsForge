# Contributing

Thanks for helping improve OpsForge.

Before changing architecture or adding a provider, read
[`docs/TEAM_ARCHITECTURE_AND_EXTENSION_GUIDE_ZH.md`](docs/TEAM_ARCHITECTURE_AND_EXTENSION_GUIDE_ZH.md)
and the repository rules in [`AGENTS.md`](AGENTS.md). Database, VM, storage,
middleware and cloud teams must also follow
[`backend/app/adapters/README.md`](backend/app/adapters/README.md).

## Development Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cd frontend/modern
npm install
npm run build
cd ../..
```

## Before Opening a Pull Request

Run:

```bash
make verify
```

which is the same set CI runs:

```bash
python -m compileall -q backend agents mcp_servers cmdb cloud a2a openwebui
python -m pytest tests
cd frontend/modern && npm run build
```

## Adding a New Domain Integration

New domains (monitoring, storage, virtualization, networking) should follow the
[host-linux plugin](plugins/host-linux/README.md) as the reference implementation:

1. Ship the integration as a plugin under `plugins/<domain>/` with a `HarnessPlugin` manifest,
   a typed `DomainActionCatalog`, skills in standard Agent Skills format and contract tests.
2. If the control plane talks to it in-process, implement a read-only adapter against
   `backend/app/adapters/contracts.py` and register it at startup.
3. Read-only first: discovery, evidence and verification exist before any action is catalogued.
4. Skills reference only actions from the plugin's action catalog; a test enforces the mapping.

See [docs/ROADMAP.md](docs/ROADMAP.md) for what is planned next.

## Design Rules

- Keep execution paths auditable.
- Do not introduce browser-side shell or arbitrary command execution.
- Put credentials in environment variables, Kubernetes Secrets, or a secret manager.
- Keep custom scoring or company-specific algorithms outside the public repository.
- Add tests for any change that touches remediation, release gates, RBAC, or runtime state.
- Keep infrastructure Adapters read-only; send approved mutations through the shared OpsJob executor.
- Treat v1 API and Adapter contracts as additive-only. Publish a parallel v2 for breaking changes.
- Re-read the real target after every mutation; an accepted API request is not recovery proof.

## Skills

Operational skills should be portable. A good skill contains symptoms, required evidence, allowed targets, allowed actions, recovery criteria, and rollback guidance.

## Security

If you find a vulnerability, do not open a public issue with exploit details. Follow `SECURITY.md`.
