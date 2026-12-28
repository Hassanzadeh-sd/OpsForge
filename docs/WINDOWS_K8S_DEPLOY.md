# Windows packaging, image sync and Kubernetes deployment guide

The release package targets PowerShell 5.1/7 on Windows 10/11 or Windows Server. Core deployment uses Helm, avoiding the old loose YAMLs that recreated PVCs, used stale images or missed approval safety parameters.

## 1. What the release package contains

- Full project source code and frontend source code
- `charts/opsforge/`: the production Kubernetes Helm chart
- `scripts/windows/Sync-K8sAgentImages.ps1`: pulls the domestic public images, or copies them into the enterprise registry
- `scripts/windows/Deploy-K8sAgent.ps1`: creates the Secret, deploys the core services, enables the node execution boundary and verifies the rollout
- `manifests/node-executor.yaml`: allows human-approved node host execution
- `manifests/observability-stack.yaml`: optional CMDB, Prometheus, kube-state-metrics
- `manifests/grafana-observability.yaml`: optional Loki, Tempo, Alloy, Grafana
- `manifests/ebpf-beyla.yaml`: optional eBPF network flow observation

The ZIP excludes `.git`, `.env`, API keys, kubeconfigs, Docker logins, the Python virtual environment and the frontend `node_modules`.

## 2. Windows prerequisites

Install and add to `PATH`:

1. Docker Desktop or the Docker CLI
2. `kubectl`
3. Helm 3
4. A kubeconfig that can reach the target Kubernetes cluster

Confirm the target cluster and node architecture:

```powershell
kubectl config current-context
kubectl get nodes -o custom-columns=NAME:.metadata.name,ARCH:.status.nodeInfo.architecture
kubectl get storageclass
```

Production deployment needs a StorageClass supporting `ReadWriteMany`, e.g. NFS, CephFS or Longhorn RWX. Never use a plain single-node `ReadWriteOnce` StorageClass as RWX.

## 3. Required images

| Order | Component | Domestic public image | Suggested private registry target |
|---|---|---|---|
| 1 | Web, API, MCP, all Agents, CMDB | `ghcr.dockerproxy.net/your-org/opsforge:5.6.0` | `registry.example.com/k8s-agent:5.6.0` |
| 2 | Approved node command executor | `ghcr.dockerproxy.net/your-org/opsforge-node-exec:1.36` | `registry.example.com/k8s-agent-node-exec:1.36` |

Both images are public and multi-arch (`linux/amd64` and `linux/arm64`); a plain `docker pull` picks the current machine architecture automatically.

Pull only the core images:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\windows\Sync-K8sAgentImages.ps1 -Platform amd64
```

Pull and push into the private registry:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\windows\Sync-K8sAgentImages.ps1 `
  -Platform amd64 `
  -PrivateRegistry registry.example.com
```

If the cluster mixes `amd64` and `arm64` nodes, a plain pull/tag/push only copies the current architecture. Use `skopeo copy --all` or `regctl image copy` to keep the full multi-arch manifest.

## 4. Optional observability images

Syncing these images is only needed when you plan to deploy the matching YAMLs:

```powershell
.\scripts\windows\Sync-K8sAgentImages.ps1 `
  -Platform amd64 `
  -PrivateRegistry registry.example.com `
  -IncludeObservability `
  -IncludeEbpf
```

The command syncs, in order: Prometheus, kube-state-metrics, Loki, Tempo, Alloy, Grafana and Beyla. With the DeepSeek API in use, the Ollama and model-download job images are not needed.

If the Kubernetes cluster can only reach the private registry, also generate the optional YAML with image addresses substituted:

```powershell
.\scripts\windows\Prepare-PrivateManifests.ps1 `
  -PrivateRegistry registry.example.com
```

The generated files live in `generated-private-manifests`, and the file name prefix is the application order. Never apply optional YAMLs that still reference public addresses to a private-network cluster.

Langfuse is optional and not pulled by default; its original manifests contain database passwords and `latest` tags that must be reviewed before production, so only use `-IncludeLangfuse` after a security review.

## 5. Recommended one-click deployment

First confirm the actual RWX StorageClass name of your company cluster. This example uses `nfs-rwx`.

Use the domestic public images directly:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\windows\Deploy-K8sAgent.ps1 `
  -StorageClass nfs-rwx `
  -ImageMode public-cn
```

Use images already mirrored to `registry.example.com`:

```powershell
.\scripts\windows\Deploy-K8sAgent.ps1 `
  -StorageClass nfs-rwx `
  -ImageMode private `
  -PrivateRegistry registry.example.com
```

If the private registry requires authentication:

```powershell
.\scripts\windows\Deploy-K8sAgent.ps1 `
  -StorageClass nfs-rwx `
  -ImageMode private `
  -PrivateRegistry registry.example.com `
  -RegistryUsername YOUR_USER
```

The script will, in order:

1. Shows the current kubeconfig context and asks you to type `DEPLOY`.
2. Create the `k8s-agent` namespace.
3. It prompts for a DeepSeek/OpenAI-compatible API key and never writes the key to a file.
4. Create and keep the Fernet key used to encrypt kubeconfigs.
5. Deploy the API and all Agents through Helm.
6. Apply `manifests/node-executor.yaml`.
7. Wait for the API and Agents rollouts to finish and print the Pod status.

Deployment parameters are fixed: every change must be approved step by step by a human, must match a skill, autonomous policy escalation is forbidden, but real Kubernetes changes after user approval are allowed.

## 6. YAML/component application order

Recommended: let Helm generate and apply the core services, and stop re-applying `manifests/deployment.yaml` and `manifests/frontend.yaml`.

The production order is:

### Required

1. Core Helm resources: `charts/opsforge/`
2. Node execution boundary: `manifests/node-executor.yaml`

Corresponding command:

```powershell
helm upgrade --install k8s-agent .\charts\opsforge `
  --namespace k8s-agent `
  --create-namespace `
  -f .\charts\opsforge\values-public-cn.yaml `
  --set serviceAccount.name=k8s-agent-sa `
  --set-string persistence.storageClass=nfs-rwx `
  --set-string config.LLM_API_BASE=https://api.deepseek.com/v1 `
  --set-string config.LLM_MODEL=deepseek-reasoner `
  --set-string config.AUTONOMOUS_OPS_ENABLED=false `
  --set-string config.OPS_STEPWISE_CONFIRMATION_REQUIRED=true `
  --set-string config.SKILL_EXECUTION_REQUIRED=true

kubectl apply -f .\manifests\node-executor.yaml
```

### Optional: built-in metrics and CMDB

Third application:

```powershell
kubectl apply -f .\manifests\observability-stack.yaml
```

If you use a private registry, change it to:

```powershell
kubectl apply -f .\generated-private-manifests\30-observability-stack.yaml
```

Then point the core services at it:

```powershell
helm upgrade k8s-agent .\charts\opsforge `
  --namespace k8s-agent `
  --reuse-values `
  --set-string config.PROMETHEUS_URL=http://k8s-agent-prometheus:9090 `
  --set-string config.CMDB_URL=http://k8s-agent-cmdb:8300
```

### Optional: logs, traces and Grafana

Fourth application:

```powershell
kubectl apply -f .\manifests\grafana-observability.yaml
```

The private registry equivalent is `generated-private-manifests\40-grafana-observability.yaml`.

### Optional: eBPF network flows

Fifth application; deploy after Loki/Alloy are available:

```powershell
kubectl apply -f .\manifests\ebpf-beyla.yaml
```

The private registry equivalent is `generated-private-manifests\50-ebpf-beyla.yaml`.

### Not applied by default

- Self-hosted Langfuse: use a separate controlled deployment repository and secret manager; this package ships no manifest with default passwords.
- `manifests/ollama-local.yaml`: not needed when using the DeepSeek API.
- `manifests/full-access-ops-clusterrolebinding.yaml`: grants `cluster-admin` and is disabled by default.
- `manifests/advanced-ops-clusterrolebindings.yaml`: apply only after a per-item permission review.
- `manifests/production-controls.yaml` and `platform-resilience.yaml`: adjust to your actual replica counts and resource quotas.

## 7. When the private registry is HTTP

If `registry.example.com` is an HTTP registry, it must be trusted in Windows Docker Desktop and in containerd/Docker on every Kubernetes node. Docker Desktop accepts it in the Docker Engine configuration:

```json
{
  "insecure-registries": ["registry.example.com"]
}
```

After editing, restart Docker Desktop. K3s/RKE2 nodes also need the matching `registries.yaml` and a service restart.

## 8. Deployment verification

```powershell
kubectl -n k8s-agent get pods -o wide
kubectl -n k8s-agent rollout status deployment/k8s-agent-opsforge-api --timeout=5m
kubectl -n k8s-agent rollout status deployment/k8s-agent-opsforge-agents --timeout=10m
kubectl auth can-i patch deployments --all-namespaces --as=system:serviceaccount:k8s-agent:k8s-agent-sa
kubectl auth can-i create pods -n opsforge-node-exec --as=system:serviceaccount:k8s-agent:k8s-agent-sa
```

Default access address:

```text
http://<any Kubernetes node IP>:30080
```
