# OpsForge enterprise unified SRE platform review script

Corresponding material: `ENTERPRISE_OPS_PLATFORM.pptx`  
Suggested duration: 25–30 minutes, with 15 more minutes for discussion and questions.  
Core purpose: invite every infrastructure team to deliver domain plugins and skills on the same OpsForge harness, sharing enterprise-grade operations, governance and security capabilities instead of rebuilding agent foundations.

## Page 1 | Infrastructure that explains itself, self-heals safely and proves recovery

Today's discussion is not about building another chatbot but about turning ops experience scattered across teams and on-call engineers into reusable organizational capability. The OpsForge goal in three sentences: infrastructure can explain what happened; every change stays within safety boundaries; and recovery must finally be proven with real state.

The current 5.6.0 has plugin services, skills, agent orchestration, approvals, execution and recovery verification in one production chain. Kubernetes is the first domain fully working; databases, VMs, storage, middleware, cloud and network do not each need a new platform — they join through the unified plugin contract.

Transition: first, why the existing approaches cannot meet enterprise SRE's completion standard.

## Page 2 | A working closed loop exists today; the next step is shared development

This page gives the conclusion. First, Kubernetes already has real evidence collection, dynamic skills, item-by-item approval, change read-back and new Pod verification. Second, the OpsForge harness already has callable plugin services, capability modes, event sourcing, traces, branches and full plugin project export. Third, what is missing now is not another generic framework but each domain team turning its expertise into plugins and skills.

What we invite is not "come help the platform team change core code" but for each team to claim its domain contract: the provider provides facts, skills provide handling experience, typed actions state what is allowed, and the verifier states what counts as recovery. Shared capabilities are maintained by OpsForge; domain capabilities are maintained by the people who know the business best.

Transition: why must the definition of "done" be unified?

## Page 3 | The three legacy approaches can never prove real business recovery

Three legacy approaches each have value but each misses a piece. Monitoring tells us there is a problem but usually cannot execute safely; models can suggest but may lack real evidence; scripts can change resources but rarely unify approvals, rollback, blast radius and success criteria.

The most critical problem: we often treat an API returning 2xx, a script exiting 0, or even the model saying "fixed" as completion. For an SRE these are only process evidence. Real completion means the target resource actually changed, the new instance actually took over, the error signals disappeared, and nothing relapsed within the stability window.

Common question: existing automation platforms also run scripts. The difference is not "can execute" but that evidence, approval, same-target read-back, recovery proof and effectiveness recording are forcibly composed into a protocol that cannot be skipped.

## Page 4 | One unified completion semantic: recovered means done

SRE Run and AI Inspection share one kernel: context enters, evidence is collected first, then the model and algorithms judge root causes and dynamically select the best-matching primary skill; multiple skills are combined serially only when necessary. All real actions must become typed changes with computed blast radius and item-by-item human approval.

After execution, the verifier does not trust the executor's verbal result; it re-reads through the same channel, the same cluster and the same resource. Only when the new state, stability window and business criteria hold do the records log "resolved". On failure it keeps the evidence, switches strategy and re-approves, continuing until recovery or human interruption.

Transition: next, look at the capabilities that can be delivered today, not future visions.

## Page 5 | Production capabilities OpsForge 5.6.0 already has

The current platform already has cluster onboarding, dual Rancher/kubeconfig channels, SRE Run, AI inspection, topology impact, the skill library, the plugin hub, traces, records and effectiveness statistics. Core ops capabilities are not reimplemented per page: chat and inspection call the same diagnosis, routing, approval, execution and verification kernel.

Skill routing ranks by live evidence; refreshing one workload dozens of times does not count each candidate match as an invocation. Only actually executed skills enter invocation statistics, and the success rate is judged by whether recovery was finally proven.

To be honest: Kubernetes has a real closed-loop implementation with 275 regressions; other domains already have contracts, scaffolds, governance interfaces and UI, but vendor connections and domain actions still need the matching teams to deliver — the platform never pretends onboarding with simulated data.

## Page 6 | Permission CrashLoops: from log root cause to a verified loop

This is our repeatedly polished real case. The system reads the current Pod's ERROR/WARNING and state first; only when the current container has no usable logs does it use the previous log to assist diagnosis. After seeing signals like `not writable` and `unable to open database file`, the model combines workload, mount and securityContext evidence to match the volume-permission recovery skill.

The policy does not hardcode a UID. Read the existing identity of the image and workload first, try least-privilege fsGroup, runAsGroup or directory ownership; escalate to the root plan only when proven ineffective, explicitly written as `runAsUser: 0`, `runAsGroup: 0`, `runAsNonRoot: false`. Every stage is a new patch, a new approval and a new verification.

5.6.0 further refined the loop: when the current-log endpoint returns 400, a ready new revision Pod with a converged rollout, stable restarts and passing business probes counts as recovery proof; the old Pod's BackOff events no longer permanently block a healthy new Pod, but a real relapse reopens the incident chain.

## Page 7 | A stable trusted kernel; domain capabilities extend through plugins

The architecture has four layers. The experience layer covers SRE Run, inspection, topology, skills, plugins and effectiveness; the plugin control plane owns capability registration, callable services, the agent loop, orchestration, approvals and event/trace; the controlled execution plane accepts only typed actions and performs blast radius, approval, execution, read-back and verification; the fact layer connects Rancher, kubeconfigs and the providers of the seven domains.

The kernel pins the semantics of the event journal, lease, job queue and snapshot through Kernel Port v1. Single-machine implementations work today and can be replaced with databases, message queues and distributed leases as load grows, without changing calling contracts or completion semantics. Teams extend capabilities and the platform scales horizontally without a rewrite.

Common question: does pluginization still require core changes? Yes, but the core only evolves when a new generic governance semantic is added; adding a vendor, resource type, diagnosis style or skill requires no core if/else — it connects through the plugin manifest's provides/requires and the typed action catalog.

## Page 8 | Borrow from generic harnesses; production control stays in OpsForge

We studied the DeepSeek harness's pluginization, dependency injection, capability composition, event-driven design and session provenance, but did not adopt a generic agent harness as the production operations control plane. The official project is still a Developer Preview aimed at generic agent composition, while enterprise SRE must also bind real assets, credential boundaries, blast radius, item-by-item approval, same-target read-back, recovery verification and effectiveness audit.

Our choice is to reuse mature ideas and avoid rebuilding the generic agent wheel, while keeping production mutation authority firmly inside OpsForge's execution gates. Plugins and sub-agents can discover, analyze and propose, but never bypass approvals to change production.

References: the DeepSeek harness official repository and architecture documents are at <https://github.com/deepseek-ai/deepseek-harness> and <https://raw.githubusercontent.com/deepseek-ai/deepseek-harness/master/docs/architecture.md>.

## Page 9 | The harness composition capabilities are already in the OpsForge production runtime

This page is not a concept mapping but the runtime landing point. Plugins declare services through provides, requires, scope and priority; the capability registry selects the real callable provider. Profiles, bundles and patches let the same capability use different implementations in local, sandbox and production without duplicating business code.

Events support observe, serial, parallel and waterfall; sessions support replay, fork, resume and tombstones; the agent loop has stage boundaries, owner jobs and context compaction. Sub-agent orchestration is read-only by default, and every mutation returns to the main approval chain. Traces place context, skills, plugins, tools, approvals, changes and verification on one timeline.

An important boundary: we did not paste external framework code into production as-is; we implemented compatible capability semantics per the OpsForge security model and recorded implemented, partial and planned items in a comparison matrix.

## Page 10 | Teams maintain only plugins; the core handles orchestration and governance

A plugin is first of all a verifiable declaration: ID, version, owner, domain, agents, provides, requires, events, scope, priority, permissions and runtime mode. The runtime automatically resolves dependencies, selects providers, loads, unloads, hot-reloads, audits and releases resources.

Security boundaries are also part of the contract. External providers default to separate containers and read-only, with credentials only via Secret references or workload identity. When mutation is needed, the plugin may only propose typed intent; OpsForge shows the diff, computes risk, waits for approval, calls the controlled executor and verifies.

The front end can now download a complete project with one click, not just a JSON: provider, skills, contract tests, Dockerfile and Kubernetes YAML. Teams no longer copy the main repository or understand the whole core.

## Page 11 | Plugin development, invocation conditions and security boundaries at a glance

The plugin hub solves two problems: users can understand it and developers can get started. Every plugin detail shows when it is invoked, which services it provides and requires, its scope and permissions, its security boundary, recent invocations, success rate and which incidents it solved.

When creating a plugin, first pick a domain template such as database, VM, storage or network, then describe services and events. The LLM can help draft manifests, schemas and skills but never automatically gains credentials or execution rights. After validation, download the complete project, debug it in a sandbox, and finally install or hot-reload through review.

In other words, the LLM reduces boilerplate for everyone while teams stay responsible for domain logic, risk and acceptance criteria.

## Page 12 | Context, skills, plugins, tools and verification on one timeline

Every real run forms a complete trace: which context was injected, what structured decision summary the model formed, which skill matched and executed, which plugin and tools were called, who approved which diff, what the execution receipt was, and what the verifier read.

Events are append-only, redacted and hash-chained, supporting replay, resume and branches; leaf branches can be deleted under audit rules. The UI never shows private model reasoning, only auditable structured decisions, evidence references and tool results — convenient for debugging and safe for sensitive reasoning.

Transition: with a unified runtime, each team's actual development flow becomes very short.

## Page 13 | Every team starts from a complete scaffold and adds only its domain capabilities

Step one: download the project from the plugin hub. Step two: implement the read-only provider with discover, evidence, verify and propose. Step three: write the skill, stating triggers, root-cause evidence, rollback and success criteria. Step four: register typed actions and forbid arbitrary commands. Step five: run contract and closed-loop tests. Step six: merge the plugin through a merge request.

Acceptance ignores lines of code and model call counts. Each team picks a real incident scenario and must: collect real evidence, generate an approvable diff, read back on the same target after execution, pass the stability window, and finally produce one "verified recovery" record.

For the database group, start with connection blocking or read-only probes; the VM group starts with service failures and disk pressure; the storage group starts with capacity, paths and mounts; the network group starts with DNS, routing, LB and policy hits.

## Page 14 | One unified contract covers different infrastructure; domain logic lives in plugins

The seven domains are not seven harnesses but seven kinds of domain agents using different plugin sets. Shared plugins cover models, CMDB, notifications, approvals, audit and knowledge; domain plugins cover asset discovery, evidence collection, action proposals and verification.

Kubernetes readiness, logs and rollouts look completely different from database replication lag, VM service state, storage path reachability or network link recovery, yet they all map to the same protocol: facts, risk, approval, action, read-back, stability windows and effectiveness.

This makes professional boundaries clearer: the platform team does not pretend to be database experts, and the database team does not maintain the agent event system or the approval UI.

## Page 15 | Models, plugins and executors all pass the production gates

Enterprise capability is first of all constraint. Evidence must satisfy freshness and root-cause counter-evidence; blast radius includes resource scope, dependencies, SLOs and batch caps; policy gates enforce allowlists, least privilege and target freezing; human approval shows the full diff, risk, rollback and verification criteria; read-after-write requires the same channel and the same UID or a forward-moving generation; recovery verification reads the real new state across a stability window.

The red lines are clear: external plugins run in separate containers and default to read-only; they cannot read secret plaintext, execute arbitrary bash/SQL, mutate directly, or bypass approvals and the verifier. Failures, timeouts or missing evidence always fail closed.

So this is not lowering security standards because AI is involved; it uses one unified harness to turn previously scattered security requirements into default, auditable, non-bypassable mechanisms.

## Page 16 | Measure value by problems actually solved, not model call counts

The effectiveness page should answer at a glance: what has OpsForge actually solved. The core metrics are verified recovered incidents, recovery success rate, average recovery time, skill effectiveness, approval latency, rollbacks and relapses. Opening any record expands the root cause, skill, approval, change, read-back and recovery evidence.

Teams are evaluated by the same standard: not who registered the most plugins, but who stably resolves real incidents and distills the experience into skills others can reuse. The metric naturally rewards quality instead of feature stacking.

## Page 17 | Kubernetes steady state → domain plugins → governance at scale

The current stage freezes the stable kernel: callable plugin services, the Kubernetes loop 5.6.0, Kernel Port v1 and 275 passing regressions. In the next one to two months, each domain claims one plugin and three high-value skills and completes a zero-core-change acceptance with a real incident.

Months two to four scale out: transactional event storage, distributed leases, durable job queues and stateless API/workers move single-instance semantics smoothly to multiple replicas. The ongoing phase adds skill ranking, offline evaluation, compliance reporting and cost governance.

Each stage's exit criterion is recovery evidence, not how many pages were built or APIs connected. That keeps the roadmap anchored on business value.

## Page 18 | The collaboration invitation

Three concrete decisions should come out of today. First, each relevant team names one plugin owner responsible for the domain contract, versioning, security and compatibility. Second, start a pilot at the scale of one plugin plus three skills, without touching the core, iterating independently from the scaffold. Third, accept with one real incident, counted as shared effectiveness only when recovery succeeds.

No team needs to rebuild the agent loop, model gateway, approvals, traces, event storage, permissions or the frontend. OpsForge has already turned those shared hard problems into the enterprise harness; the most valuable contribution from each team is putting what actually works in their domain into plugins and skills.

Closing line: let us turn individual firefighting experience into organizational capability, so infrastructure can explain itself, self-heal safely and prove recovery. The OpsForge core is guarded together by the platform, and domain capabilities are owned together by the teams.

## Post-meeting action list

1. Each team commits a plugin owner and the first real incident scenario.
2. Download the project from the plugin hub and implement the read-only provider plus 3 skills.
3. Complete self-testing with contract tests, sandbox tests and closed-loop fault injection.
4. Connect to the test environment through security review and a merge request.
5. Use "verified recovery, success rate, MTTR and relapse rate" as the joint acceptance metrics.
