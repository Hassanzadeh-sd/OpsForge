# OpsForge vs the official DeepSeek harness capability matrix

Updated: 2026-08-14  
Official reference: [`deepseek-ai/deepseek-harness`](https://github.com/deepseek-ai/deepseek-harness), with the OpsForge audit baseline `0.1.0-rc.5`.

## Conclusion

OpsForge adopts the official harness's composition and runtime ideas without copying its production permission model. Generic agent capabilities compose through plugin services; enterprise infrastructure mutations always stay inside OpsForge's trusted kernel and human approval chain. Domain teams then deliver only plugins and skills without exposing kubeconfigs, DBA accounts, cloud credentials or arbitrary bash to dynamic code.

## Comparison

| Capability | OpsForge 5.6.0 | Enterprise constraints |
|---|---|---|
| Everything is a plugin | Shared plugins, domain plugins, domain agents, planner, skill router, executor and verifier all have manifests and stable service names | The historical composition root keeps shrinking; new domain capabilities must not pile into the core |
| Provider / consumer and dependency injection | `provides` / `requires`, SemVer constraints, scope and priority resolution; built-in services bind to real callable providers | Missing dependencies stay pending; default full permissions are forbidden |
| Profile / Bundle / Patch | Ordered composition, environment overrides, enable/disable and provider replacement | Production online writes are off by default; all changes audited |
| Event-driven | observe, serial, parallel and waterfall typed events | Gates can only add restrictions; approvals cannot be short-circuited |
| Reversible effects / lifecycle | mount, unmount, reload, reverse-order release, dependency re-resolution | Failed resource release never swallows audit facts |
| Agent loop | Bounded evidence→plan→action→verify loop, failure fallback, stop conditions and owner-scoped jobs | Model output cannot execute directly |
| Multi-agent orchestration | Domain agents + shared capabilities + domain plugins/skills; bounded delegation, join and cancel | Sub-agents inherit narrower permissions and target scopes |
| Context injection / compaction | Importance compression, prioritizing ERROR/WARNING, Pod/Workload, PVC/PV, approvals and failed actions | Tokens, kubeconfigs and full private reasoning chains are never injected |
| Tool pipeline | Typed action → risk/blast radius → approval → target guard → executor | Arbitrary bash/SQL/HTTP mutations are not part of the plugin contract |
| Event sourcing | Append-only events, hash chains, replay, fork, resume, sub-sessions, audit tombstones | Deletion is a traceable tombstone that never erases root-session facts |
| Trace | Input/model/tool timeline, context summaries, model decision summaries, skills, plugins, approvals, execution and recovery spans | Shows auditable decisions; never shows hidden reasoning chains or keys |
| Sandbox / permissions | External providers run in separate containers with read-only root filesystems, permission manifests, digest trust and network allowlists | `kubernetes:mutate`, `ops:execute` and `secrets:read` are never delegated |
| Model-assisted plugin development | Forms or a compatible model generate manifests; after schema/permission validation the full source project is downloadable | Generated projects default to `implemented: false` and cannot impersonate a real integration |
| Plugin marketplace foundation | Package catalog, versions, dependencies, profiles, load/unload, details, invocation records and team categories | Enterprise internal reviewed catalog first; a public market comes later |
| Kubernetes closed loop | Rancher/kubeconfig evidence, single primary skill, item-by-item approval, real patches, same-channel read-after-write, stable verification with new Pod/rollout/restarts/logs/events | HTTP 2xx, old Pod health or a model claim are never success |

## Why we do not simply replace it with the official runtime

1. The official project is still a Developer Preview; versions and the plugin ABI may change in breaking ways.
2. The official project targets generic agents; OpsForge must also handle production credentials, real infrastructure write permissions, blast radius, step-by-step approval, same-target read-back and SRE recovery proof.
3. Dynamic code isolation is not a security boundary. OpsForge puts external providers into separate containers and only lets them return read-only facts and typed proposals.
4. OpsForge already has Rancher/kubeconfig, skill memory, change execution, recovery verification, records and enterprise deployment assets; a full rewrite would duplicate work and add migration risk.

The official harness can stay connected as an optional planner/experimental runtime but holds no production mutation authority.
