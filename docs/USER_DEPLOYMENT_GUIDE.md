# OpsForge user and deployment guide

This guide targets platform users, deployment staff and on-site operators. For development code, module owners, database/VM/storage integration and AI/vibe-coding compatibility rules, see [the OpsForge code architecture and extension guide](TEAM_ARCHITECTURE_AND_EXTENSION_GUIDE.md).

## 1. What the product is

OpsForge is a full-stack infrastructure reliability control platform for Kubernetes, Rancher multi-cluster, databases, VMs, middleware, enterprise storage and hybrid cloud. It organizes resource evidence, CMDB topology, Prometheus metrics, logs, traces, LLM diagnosis and controlled remediation into one closed loop:

```text
Detect anomaly -> Collect evidence -> Judge root cause -> Compute impact -> Generate a plan
        -> Human confirmation -> Execute the change -> Verify recovery -> Record the outcome
```

The platform never executes arbitrary shell from LLM output. Every write must enter the action allowlist, risk gate, human confirmation, least-privilege execution and recovery verification.

The selection, capability mapping and production security boundaries of the official DeepSeek harness are described in
[OpsForge x official DeepSeek harness integration design](DEEPSEEK_HARNESS_INTEGRATION.md).

## 2. How to use the main features

### SRE Run

1. Select the cluster, Namespace and Workload, or keep "All".
2. Describe the symptom, for example "a business Pod keeps CrashLoopBackOff".
3. Review the evidence, root cause, impact scope and the controlled ops plan.
4. Verify the target and the change contents, then click execute.
5. In the execution flow you can watch logs, Events, change receipts and recovery verification.

Problems unrelated to Kubernetes automatically switch to normal LLM question answering.

### Full-stack resources

"Full-stack resources" connects infrastructure beyond Kubernetes, including databases, VMs, Kafka/MQ, enterprise storage and public cloud resources.

1. Configure `INFRASTRUCTURE_RESOURCES_JSON` in the ConfigMap, or configure per type via `DATABASE_TARGETS_JSON`, `VM_TARGETS_JSON`, `MIDDLEWARE_TARGETS_JSON` and `STORAGE_TARGETS_JSON`.
2. Open "Full-stack resources" and pick the resource type and target resource.
3. Click "AI SRE inspection"; the platform runs read-only probes, reads resource metrics, matches full-stack ops skills and lets the LLM generate a controlled dry-run plan.
4. Real changes to databases, VMs, storage and cloud platforms must be submitted to the enterprise-controlled executor pointed to by `INFRASTRUCTURE_ACTION_WEBHOOK_URL`; the platform never runs arbitrary shell or SQL.
5. When the executor returns, the platform continues with audit, recovery verification and effectiveness recording.

Example resource configuration:

```json
[
  {
    "id": "prod-mysql-01",
    "type": "database",
    "engine": "mysql",
    "name": "Production order MySQL",
    "host": "db.example.com",
    "port": 3306,
    "business_service": "order",
    "criticality": "high",
    "metrics": { "connections_percent": 91, "replication_lag_seconds": 72 }
  },
  {
    "id": "vm-logstash-01",
    "type": "virtual_machine",
    "provider": "virtualization-platform",
    "name": "Logstash VM 01",
    "host": "192.0.2.31",
    "port": 22,
    "business_service": "logging",
    "metrics": { "disk_percent": 89, "memory_percent": 82 }
  }
]
```

### AI inspection

1. Select all clusters or a specific cluster and Namespace.
2. Production mode additionally checks single replicas, resource limits, probes, mutable images, high privileges and potential risks.
3. The anomaly queue is ranked by severity, failure type, impact, redundancy and evidence confidence.
4. When auto-remediation is off, review each dry run and confirm execution.
5. With auto-remediation enabled, only low and medium risk actions that pass the gates run automatically; high-risk actions still need human confirmation.

### Ops skill library

Ops skills inject senior operators' experience into the platform. It is not a script market, nor a way to let the LLM run arbitrary commands; it is a structured runbook.

1. Open "Resource events -> Skill library".
2. Fill in the skill name, category, risk, matching symptoms, required evidence, diagnostic steps, allowed actions and recovery criteria.
3. Click "Test match", enter an incident description and confirm the AI picks the right skill.
4. After saving, SRE Run and AI Inspection automatically reference the matched skill.
5. Execution still goes through dry run, human confirmation, the action allowlist, audit and recovery verification.

| Field | What to write |
|---|---|
| Skill name | An ops capability that is obvious at a glance, e.g. "PVC Pending static PV restore" |
| One-line description | What problem this experience solves and when not to use it |
| Symptom keywords | CrashLoopBackOff, FailedMount, permission denied, etc. |
| Required evidence | previous_logs, events, storage_chain, db_locks, vm_disk_usage, etc. |
| Diagnostic steps | The real on-call order, one step per line |
| Allowed actions | Must come from the platform action catalog, e.g. patch_workload, create_pvc |
| Recovery criteria | pod_ready, pvc_bound, error_rate_recovered, etc. |
| Risk level | low, medium, high; high risk always needs human confirmation |

### Topology impact

- 2D mode suits everyday inspection of ownership and key dependencies.
- 3D mode shows each cluster as a spherical galaxy and supports dragging, zooming and reset.
- After selecting a node, run AI impact analysis to see upstream, downstream, critical paths, amplification factors and blast radius.
- Topology facts come from the CMDB and cluster resources; the LLM explains them while deterministic algorithms compute the numbers.

### External data flow

"External data flow" only shows traffic crossing the cluster boundary, including:

- External systems calling in-cluster Services, Ingresses or Workloads.
- In-cluster applications calling external databases, APIs, middleware, object storage or other enterprise systems.
- An application in one cluster calling a service in another cluster, e.g. the Kafka/ELK data path of a middleware cluster.

In the page, `observed` means real observations from Hubble, Kiali, Service Mesh, eBPF or an in-house traffic system; `inferred` means flows derived from Pod environment variables, startup arguments, Service ExternalName, Endpoints, Ingresses and CMDB relationships. Without a real traffic system connected, the platform never fabricates byte counts or QPS.

Optional configuration:

| Configuration | Purpose |
|---|---|
| `CNI_PLUGIN_MODE` | Current cluster CNI plugin: `auto`, `flannel`, `canal`, `calico` or `cilium` |
| `EBPF_FLOW_PROVIDER` | Observation source type, default `auto`; can be `flannel`, `canal`, `calico` or `goldmane` |
| `EBPF_FLOW_URL` | HTTP API of the enterprise eBPF collector; recommended for production |
| `FLANNEL_EBPF_FLOW_URL` | External eBPF collector HTTP API for flannel clusters |
| `CANAL_EBPF_FLOW_URL` | HTTP API of the canal/eBPF collector for canal clusters |
| `CALICO_FLOW_URL` / `CALICO_GOLDMANE_FLOW_URL` | Calico Flow Logs, Whisker/Goldmane or an enterprise flow API |
| `HUBBLE_FLOW_URL` / `HUBBLE_RELAY_HTTP_URL` | Cilium Hubble flow JSON endpoints |
| `BEYLA_LOKI_FLOW_ENABLED` | When no eBPF service exists, read Beyla's `network_flow` logs from Loki; default `true` |
| `BEYLA_LOKI_NAMESPACE` | Beyla collector namespace, default `opsforge-ebpf` |
| `EBPF_TOPOLOGY_FUSION_ENABLED` | Whether real eBPF-observed edges are fused into topology impact analysis, default `true` |
| `FLOW_OBSERVATION_URL` | Hubble/Kiali/in-house traffic API returning flows/items/data arrays |
| `FLOW_OBSERVATION_TOKEN` | Token for the traffic API; keep it in a Secret for production |
| `CLUSTER_INTERNAL_DOMAINS` | Recognized in-cluster domains, default `svc,svc.cluster.local,cluster.local` |
| `EXTERNAL_FLOW_CLUSTER_DOMAINS_JSON` | Mark specific domain suffixes as cross-cluster, e.g. `[{"domain":".mid.example","cluster":"middleware"}]` |

Permission boundaries:

- The main OpsForge container never runs eBPF capture itself and needs no `privileged`, `hostNetwork` or extra Linux capabilities.
- If the cluster has no eBPF service, deploy the built-in Beyla collector from scratch:

```bash
kubectl apply -f manifests/grafana-observability.yaml
kubectl apply -f manifests/ebpf-beyla.yaml
kubectl rollout restart deployment/opsforge -n k8s-agent
```

- Beyla runs as a DaemonSet in the `opsforge-ebpf` namespace and emits `network_flow` logs; Alloy ships them to Loki and the platform fuses that real traffic into "Topology Impact" and "External data flow".
- flannel: flannel handles basic L3 networking and has no Hubble-style flow API; use the Beyla collector above, or connect an approved enterprise collector such as DeepFlow/Pixie/Tetragon and set `FLANNEL_EBPF_FLOW_URL` or `EBPF_FLOW_URL`.
- canal: canal is usually the flannel data plane plus Calico policy; prefer `CANAL_EBPF_FLOW_URL`, or the Calico Flow/Goldmane API.
- calico: use `CALICO_FLOW_URL` or `CALICO_GOLDMANE_FLOW_URL`; the platform parses the common Calico `src_* / dst_* / action / proto / bytes` fields.
- cilium: if the cluster already has Cilium/Hubble, put the Hubble/Relay or enterprise collector HTTP address into `HUBBLE_FLOW_URL` or `HUBBLE_RELAY_HTTP_URL`.
- If your security organization demands finer-grained permissions, Beyla's `privileged: true` can be reduced to the officially supported Linux capabilities; verify kernel and container runtime compatibility on a test cluster before production review.
- The main app keeps running non-root with a read-only root filesystem; runtime state goes to the `/var/lib/opsforge` PVC and temporary caches to `/tmp`.

### Release governance and error budgets

- The default SLO is 99.9%; the 30-day error budget is about 43.2 minutes.
- Freeze new features and regular releases when the error budget is exhausted.
- Regular releases support changes to existing Workloads and publishing new Workload YAML.
- The emergency channel only allows stable-version rollback, restoring accidentally deleted config and controlled restarts.
- The emergency channel only exempts the error budget freeze, never the YAML safety checks, approvals, audit and recovery verification.

### Model lab

- Supports OAuth enterprise models with Token URL + Base URL.
- Supports OpenAI-compatible models with Base URL + API key.
- Switch models and benchmark six ops capability dimensions on the same inspection evidence.
- Real fix rates, recovered Pod counts and risk reduction are tracked separately in "Operational Effectiveness".

### Knowledge base and observability

- The knowledge base imports text, PDF, Word and other files and searches them by product knowledge or ops runbook.
- The observability module shows traces, tokens, latency, throughput, cost, tool calls and data flows.
- Langfuse can be turned off; core ops still work but model trace analysis shrinks.

## 3. Pre-deployment preparation

You will need:

- A deployable Namespace, default `k8s-agent`.
- A reachable image registry.
- A Rancher URL and token, or this cluster's ServiceAccount permissions.
- LLM OAuth client credentials, or an API key.
- Optional Prometheus, CMDB, Langfuse, Loki, Tempo, Grafana.
- The default StorageClass for runtime audit, observability data and local model data; current manifests standardize on `standard`.

Never put real tokens, client secrets or API keys into ConfigMaps or Git.

### Persistent storage

The Kubernetes manifests of this project mount all data that must survive on a PVC; the default StorageClass is `standard`:

| PVC | Purpose | Default size |
|---|---|---:|
| `opsforge-runtime-store` | Runtime data: ops audit, SLO, release governance, model experiments, UI-added ops skills, knowledge base index | 5Gi |
| `k8s-agent-prometheus-data` | Local Prometheus metrics | 30Gi |
| `k8s-agent-loki-data` | Loki log data | 20Gi |
| `k8s-agent-tempo-data` | Tempo trace data | 20Gi |
| `k8s-agent-grafana-data` | Grafana dashboards, datasources and local config | 5Gi |
| `langfuse-postgres-pvc` | Local Langfuse PostgreSQL data | 10Gi |
| `ollama-models-pvc` | Local Ollama model files | 50Gi |

If a PVC with the same name already exists, Kubernetes does not allow in-place changes to `storageClassName` or `accessModes`. For migrations, back up the old PVC data first, delete the PVC and re-apply; or create a differently named PVC and update the Deployment's `claimName`.

## 4. Build images

The repository script is recommended because it configures domestic Python, Node and system package mirrors:

```bash
./scripts/build-push.sh
```

You can also build a single image manually:

```bash
docker build --target backend-runtime -t <registry>/opsforge-api:<tag> .
docker push <registry>/opsforge-api:<tag>
```

The `backend-runtime` image already contains `frontend/dist`, so building a separate `frontend-runtime` is unnecessary by default. Only set `BUILD_WEB_IMAGE=true` and build the extra web image when you explicitly deploy Nginx separately.

Change the API image addresses in `manifests/deployment.yaml` and `manifests/frontend.yaml` to your actual addresses; production should pin immutable digests.

## 5. Configure secrets

Configure at least the keys required by the LLM or Rancher. The sample key names follow; real values come from your secret manager, External Secrets or manual creation:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: k8s-agent-oauth
  namespace: k8s-agent
type: Opaque
stringData:
  OAUTH_CLIENT_ID: "<client-id>"
  OAUTH_CLIENT_SECRET: "<client-secret>"
  RANCHER_TOKEN: "<rancher-token>"
```

Model, Rancher and observability addresses live in the `k8s-agent-config` ConfigMap of `manifests/deployment.yaml`.

## 6. Key environment variables

| Variable | Purpose |
|---|---|
| `RANCHER_URL` | Rancher address |
| `RANCHER_CLUSTER_IDS=all` | Enumerate all clusters visible to the token |
| `PROMETHEUS_URL` | Central Prometheus address |
| `PROMETHEUS_CLUSTER_LABELS` | Candidate labels for multi-cluster metrics |
| `CMDB_URL` | CMDB service address |
| `LLM_API_BASE` | OpenAI-compatible model endpoint |
| `OAUTH_TOKEN_URL` | OAuth token endpoint |
| `MODEL_PROFILES_JSON` | Multi-model registry configuration |
| `OPS_MUTATION_ENABLED` | Whether controlled changes can be submitted |
| `AUTONOMOUS_OPS_ENABLED` | Whether automatic policy escalation is allowed |
| `ALLOWED_NAMESPACES` | Namespace allowlist that the local MCP can write |
| `DEFAULT_IMAGE_PULL_SECRET` | Enterprise-approved imagePullSecret injected when image pulls fail |
| `AUTO_OPS_CONFIGMAP_TEMPLATES_JSON` | Approved ConfigMap templates for automatic recovery, indexed by `namespace/name` or `name` |
| `AUTO_OPS_STATIC_PV_TEMPLATE_JSON` | Approved template that allows automatic static PV creation |
| `AUTO_OPS_STATIC_PV_NFS_SERVER` / `AUTO_OPS_STATIC_PV_NFS_BASE_PATH` | Controlled backend paths required for NFS static PV recovery |
| `OPS_SKILL_ROOT` | Root path of the Agent Skills standard directory; mount a PVC in production |
| `OPS_SKILL_STORE_PATH` | Legacy JSON registry path, used only for automatic migration |
| `INSPECTION_SKILL_ROUTER_ENABLED` | Whether inspection enables skill routing with "semantic matching + LLM batch review" |
| `RELIABILITY_STORE_PATH` | Persistence path for SLO and release audit records |
| `IMAGE_SECURITY_SCAN_URL` | Optional image security scanning service; release governance POSTs `{images:[...]}` and includes the result in risk decisions |
| `LANGFUSE_ENABLED` | Whether Langfuse is enabled |
| `INFRASTRUCTURE_RESOURCES_JSON` | Unified resource list for non-Kubernetes resources: database, virtual_machine, middleware, storage, cloud_service |
| `DATABASE_TARGETS_JSON` / `VM_TARGETS_JSON` | Resource lists dedicated to databases and VMs; handy when separate teams maintain them |
| `MIDDLEWARE_TARGETS_JSON` / `STORAGE_TARGETS_JSON` | Resource lists dedicated to middleware and storage |
| `INFRASTRUCTURE_ACTION_WEBHOOK_URL` | Enterprise-controlled executor endpoint for real DB, VM, storage and cloud changes |
| `INFRASTRUCTURE_LLM_PLANNER_ENABLED` | Whether the LLM generates full-stack dry-run plans on top of deterministic evidence |

`RANCHER_CLUSTER_IDS=all` does not bypass Rancher permissions. The token needs read or write access on every target cluster.

## 7. Deployment order

```bash
kubectl apply -f manifests/rbac.yaml
# Optional: enable global advanced ops, including all-namespace remediation, node isolation, static PV creation and release governance.
# For production, keep AUTONOMOUS_OPS_ENABLED=false and let a human confirm every change.
kubectl apply -f manifests/advanced-ops-clusterrolebindings.yaml
kubectl apply -f manifests/deployment.yaml
kubectl apply -f manifests/frontend.yaml
kubectl apply -f manifests/observability-stack.yaml
kubectl apply -f manifests/grafana-observability.yaml
```

The observability stack can be deployed selectively based on the organization's existing platform. After updates run:

```bash
kubectl rollout restart deployment/opsforge -n k8s-agent
kubectl rollout restart deployment/k8s-agent-api -n k8s-agent
kubectl rollout status deployment/k8s-agent-api -n k8s-agent
```

## 8. Post-deployment checks

```bash
kubectl get pod,svc,pvc -n k8s-agent
kubectl logs deployment/k8s-agent-api -n k8s-agent --tail=200
kubectl get --raw /readyz
```

Browser checks:

1. The Agent status in the lower left is not fully offline.
2. The Integrations page shows the Rancher, CMDB and Prometheus configuration status.
3. The resources page can switch between clusters.
4. Release governance can create risk decision records.
5. SRE Run can stream responses and show a dry run or an executable plan.

## 9. Writing and adding ops skills

Skills inject senior operators' experience into the platform. The current implementation follows the Agent Skills open specification: every skill is a directory with `SKILL.md` as the cross-agent readable body and `references/ops-policy.yaml` holding the OpsForge evidence, action and recovery gates. SRE Run uses skills with progressive disclosure: "metadata discovery -> load the body on match".

```text
ops-skills/
└── pvc-pending-recovery/
    ├── SKILL.md
    ├── agents/
    │   └── openai.yaml
    └── references/
        └── ops-policy.yaml
```

### Where to add skills in the UI

Open **Skill library** in the left menu:

1. Fill in the skill name, category, risk, owner and a one-line description.
2. Enter symptom keywords such as `CrashLoopBackOff`, `FailedMount`, `permission denied` or `ImagePullBackOff`.
3. Multi-select logs, Events, Workload config, topology, metrics, the storage chain or node status from the "Required evidence" menu.
4. Write the diagnostic steps, one step per line, following the real on-call workflow.
5. Pick controlled actions from the "Allowed actions" menu. Every action can be opened to see its purpose, when it applies, its risk level, whether it can run automatically and how to roll back.
6. Multi-select target types and objective recovery criteria from the "Applies to" and "Recovery criteria" menus.
7. Click **Save and generate skill package**, then type an incident description into **Match test** on the right and watch whether the AI picks the skill.

The existing front-end injection stays compatible: form fields, the save endpoint, match testing, SRE Run and AI Inspection keep working; only the underlying storage changed from a single JSON to the standard directory package.

### Import, export and migration

- Click **Export** on a skill card to get a portable ZIP that works with Codex, Claude Code or any other Agent Skills compatible agent.
- Click **Import skill** to upload a standard ZIP. A generic skill containing only `SKILL.md` imports as "instructional" and gains no cluster write permissions.
- OpsForge skills with `references/ops-policy.yaml` restore their structured evidence, actions and recovery criteria.
- `scripts/` in the ZIP can travel with the package but is always untrusted on this platform; only a `script_id` registered in `OPS_APPROVED_SCRIPTS_JSON` becomes an execution candidate.
- The legacy `OPS_SKILL_STORE_PATH` JSON migrates automatically to `OPS_SKILL_ROOT` at startup; the directory package becomes the source of truth afterwards.
- The Kubernetes deployment mounts `/var/lib/opsforge` on the `opsforge-runtime-store` PVC, so skills added in the UI survive Pod rebuilds.

### Optional enterprise-approved scripts

Skills can choose "allow script handling", but pasting arbitrary shell, `kubectl` or script bodies into the UI is not allowed. The correct flow is:

1. The script is reviewed by the operations owner and then enters the organization's script execution platform.
2. Configure `OPS_APPROVED_SCRIPTS_JSON` in the ConfigMap of `manifests/deployment.yaml`; register only the script ID, name, purpose, risk, allowed targets and required evidence.
3. The operator enables "Enterprise-approved scripts" in the Skill library UI and selects the script ID.
4. Multi-select the trigger conditions and state in writing which exact fault scenario may trigger the script.
5. After a skill matches, the script only becomes a candidate action; complete evidence, target authorization, human confirmation, timeout limits and audit are still required.

Example configuration:

```yaml
OPS_APPROVED_SCRIPTS_JSON: >-
  [{"id":"inspect-pvc-permission",
    "name":"PVC directory permission check",
    "description":"Read-only check of mount directory owner and permissions",
    "risk":"medium",
    "runner":"enterprise-script-runner",
    "allowed_targets":["Pod","PVC"],
    "required_evidence":["previous_logs","storage_chain"]}]
```

Script trigger scenarios should be written concretely, for example:

```text
The Pod crashed 3 times in a row, the previous log clearly shows permission denied,
The PVC is Bound, and the Workload securityContext does not match the storage directory permissions.
Never trigger based only on the user's description without logs or storage-chain evidence.
```

### Recommended style

A good skill reads like a short, precise runbook:

- Symptoms should stay close to real alert words, not vague descriptions.
- Evidence must be readable: logs, Events, Pod status, YAML, Prometheus metrics.
- Steps must be executable; avoid vague phrases like "use judgement" that cannot be automated.
- Allowed actions must stay within the platform's controlled actions; never write raw `kubectl` commands or shell.
- Recovery criteria must be objective: Ready, rollout completion, stable error rate, latency or restart counts.

Example:

```text
Skill name: fix a CrashLoop caused by PVC permissions
Category: storage
Risk: medium
Symptom keywords: CrashLoopBackOff, permission denied, FailedMount, PVC
Required evidence: previous_logs, events, workload_spec, pvc_status, security_context
Diagnostic steps:
1. Read the previous log and confirm whether the mount directory permissions are insufficient.
2. Read the Pod Events and confirm the PVC is mounted and not a scheduling failure.
3. Read the Workload securityContext and confirm runAsUser/fsGroup matches the storage directory permissions.
4. Read the PVC/PV and StorageClass and confirm the volume binding is healthy.
Allowed actions: patch_workload, recreate_pod
Recovery criteria: pod_ready, rollout_complete, restart_count_stable
```

### How skills take effect

- SRE Run: after the user describes a problem, the platform matches skills first and then decides which evidence to collect and which dry-run plan to generate.
- AI inspection: after an inspection finds anomalies, it matches the symptoms against the skill library and prefers high-confidence plans with controllable risk.
- Auto-remediation: skills only contribute expert experience and the allowed action range; real execution still goes through the platform action catalog, RBAC, risk gates, audit and human confirmation.

If nothing matches, the platform falls back to the generic diagnosis flow and shows "insufficient evidence" plus what is missing.

## 10. Frequently asked questions

### Release audit reports a read-only filesystem

Apply the updated `manifests/frontend.yaml`. The main audit writes to the `/var/lib/opsforge` PVC; the container `/tmp` has an `emptyDir` mounted as a Python temp and emergency path. When the UI shows the "emergency storage" notice, submissions still work, but restore PVC writes soon so a Pod rebuild does not lose temporary audits.

### You can only see one Rancher cluster

Confirm `RANCHER_CLUSTER_IDS=all` and that the token can call `/v3/clusters` and see multiple clusters. Clusters the account cannot see cannot be managed by the platform.

### Prometheus data is all zeros

Confirm the central Prometheus aggregates cluster metrics with a unified `cluster` or `rancher_cluster_id` label. Without central aggregation the platform tries the Rancher metrics API, and every cluster needs metrics-server installed.

### The ops plan has no execute button

The usual cause is a missing target Workload, insufficient evidence, a high-risk action, the server-side write switch being off, or insufficient RBAC. Check "why nothing was executed this round" and the permission steps in the plan.

### Image pull, PVC and ConfigMap problems still not fixed

These three problem classes first need the enterprise-approved parameters in a ConfigMap or Secret:

- Image authentication: configure `DEFAULT_IMAGE_PULL_SECRET` and make sure a Secret with that name already exists in the target namespace.
- Missing PVC/PV: configure a default StorageClass, or configure `AUTO_OPS_STATIC_PV_TEMPLATE_JSON` / the NFS backend parameters.
- Missing ConfigMap: configure `AUTO_OPS_CONFIGMAP_TEMPLATES_JSON`; the platform only creates approved templates and never lets the LLM invent configuration content.

The target namespace must also bind `k8s-agent-remediator`, otherwise only permission remediation steps are shown and no change is submitted.

### Post-mortem Agent offline

Check `POSTMORTEM_AGENT_URL`, the Service port 8103 and `/health`. Never give the frontend API a Pod-internal `localhost` address.

## 11. Production security requirements

- The console connects through the organization's OIDC/OAuth2 Proxy; do not expose Basic Auth directly.
- Production must verify the enterprise CA and must not disable TLS verification long-term.
- The web container mounts no ServiceAccount and no keys.
- Read-only by default; write permissions are granted per Namespace through separate RoleBindings.
- If `manifests/advanced-ops-clusterrolebindings.yaml` is enabled, the platform gets global controlled write permissions but still not `cluster-admin`; keep human confirmation, audit and a second high-risk confirmation.
- Images use digests, signing, SBOMs and vulnerability scanning.
- Kubernetes Audit and application audit are archived together to tamper-proof storage.
- First verify CrashLoop, OOM, PVC, DNS, RBAC, LLM timeout and cancellation flows on an isolated test cluster.
