# Linux import and new Rancher migration guide

This guide deploys k8s-agent to a Kubernetes cluster reachable from a Linux management machine and switches to a new Rancher environment.

## Important security handling

`RANCHER_TOKEN` must not appear in the production ConfigMap. Bearer tokens, OAuth client secrets, webhooks and cloud keys belong in Kubernetes Secrets or the enterprise secret manager.

The release package stores no real tokens. The deployment script reads the new Rancher token with terminal echo disabled and writes it into the `k8s-agent-oauth` Secret. Because the token already appeared in chat content and the old ConfigMap, revoke the old and new tokens once migration verification finishes and issue replacements.

## Configuration changes

Production values live in:

```text
charts/opsforge/values-production.example.yaml
```

Key changes:

- The Rancher address switches to the new test Rancher.
- `RANCHER_TOKEN` was removed from the ConfigMap and is now injected through the `k8s-agent-oauth` Secret.
- All legacy service addresses become the Helm-generated `k8s-agent` / `k8s-agent-agents` services.
- `fullnameOverride: k8s-agent`, so Deployment and Service use the production resource names.
- The Huawei NAS StorageClass stays `rwx-storage-class` with `ReadWriteMany` access.
- Internal vLLM, Embedding, Langfuse, Prometheus, Loki, Tempo and Grafana addresses stay as they are.
- Runtime data paths are pinned by the chart to the `/var/lib/opsforge` PVC.
- `AUTONOMOUS_OPS_ENABLED=false`。
- `OPS_STEPWISE_CONFIRMATION_REQUIRED=true`。
- `SKILL_EXECUTION_REQUIRED=true`。
- `ALLOWED_NAMESPACES=k8s-agent` stays at the current production limit; change it to `all` only when cross-namespace changes are explicitly allowed.

## 1. Extract on a Linux machine

```bash
tar -xzf k8s-agent-linux-<version>.tar.gz
cd k8s-agent-linux-<version>
chmod +x scripts/linux/*.sh
```

Check the target environment:

```bash
kubectl config current-context
kubectl get nodes -o custom-columns=NAME:.metadata.name,ARCH:.status.nodeInfo.architecture
kubectl get storageclass
getent hosts rancher.example.com
```

## 2. Sync images to the private registry

If the nodes are all `amd64`:

```bash
./scripts/linux/Sync-K8sAgentImages.sh \
  --platform amd64 \
  --registry registry.example.com
```

Upload the required images in this order:

1. `registry.example.com/platform/opsforge:5.6.0`
2. `registry.example.com/platform/opsforge-node-exec:1.36`

If you also deploy the built-in observability components:

```bash
./scripts/linux/Sync-K8sAgentImages.sh \
  --platform amd64 \
  --registry registry.example.com \
  --include-observability \
  --include-ebpf
```

This keeps uploading Prometheus, kube-state-metrics, Loki, Tempo, Alloy, Grafana and Beyla. With an internal vLLM/DeepSeek gateway, the Ollama images are not needed.

## 3. Create the private registry pull Secret (when the registry requires auth)

```bash
kubectl create namespace k8s-agent --dry-run=client -o yaml | kubectl apply -f -

kubectl -n k8s-agent create secret docker-registry regcred \
  --docker-server=registry.example.com \
  --docker-username='<username>' \
  --docker-password='<password>'
```

Never write the private registry password into Git or YAML.

## 4. Deploy and switch Rancher

Private registry without authentication:

```bash
./scripts/linux/Deploy-K8sAgent.sh \
  --storage-class rwx-storage-class \
  --image-mode private \
  --registry registry.example.com
```

The private registry requires `regcred`:

```bash
./scripts/linux/Deploy-K8sAgent.sh \
  --storage-class rwx-storage-class \
  --image-mode private \
  --registry registry.example.com \
  --image-pull-secret regcred
```

The script prompts in order:

1. Type `DEPLOY` to confirm the current kubeconfig context.
2. Enter the new Rancher Bearer Token; the terminal does not echo it.
3. Enter the internal model gateway OAuth Client ID.
4. Enter the OAuth Client Secret; the terminal does not echo it.

Langfuse's `public-key` / `secret-key` still come from the separate `k8s-agent-langfuse` Secret; notification keys such as Lark, DingTalk, WeCom, Slack or generic webhooks should also be re-injected from the original Secret management system. Do not copy those values into ConfigMaps or the release package.

If the target namespace already has the right `k8s-agent-oauth`, only replace the Rancher token and reuse the OAuth credentials:

```bash
./scripts/linux/Deploy-K8sAgent.sh \
  --storage-class rwx-storage-class \
  --image-mode private \
  --registry registry.example.com \
  --reuse-oauth-credentials
```

If an old hand-made `k8s-agent-config` or `k8s-agent-sa` already exists in the same namespace, Helm refuses to adopt it. The script stops first; after you confirm the backup and adoption are correct, add:

```bash
--adopt-existing-resources
```

The script first saves the old resources into `migration-backup-<timestamp>`, then adds Helm ownership. If the old resources belong to another Helm release, evaluate that release's uninstall/rollback strategy first instead of taking over directly.

## 5. YAML application order

Core resources are installed by Helm; do not re-apply the old `manifests/deployment.yaml` and `manifests/frontend.yaml`.

The order is:

1. `charts/opsforge/` + `values-production.example.yaml`: core API, Agents, RBAC, PVC, Service.
2. `manifests/node-executor.yaml`: the node command execution boundary used after skill matching and human approval.
3. `manifests/observability-stack.yaml`: optional CMDB, Prometheus, kube-state-metrics.
4. `manifests/grafana-observability.yaml`: optional Loki, Tempo, Alloy, Grafana.
5. `manifests/ebpf-beyla.yaml`: optional eBPF network flows; deploy after Loki/Alloy are available.

The core Helm command is equivalent to:

```bash
helm upgrade --install k8s-agent ./charts/opsforge \
  --namespace k8s-agent \
  --create-namespace \
  --values ./charts/opsforge/values-production.example.yaml \
  --set-string image.repository=registry.example.com/platform/opsforge \
  --set-string image.tag=5.6.0 \
  --set-string config.NODE_EXEC_IMAGE=registry.example.com/platform/opsforge-node-exec:1.36

kubectl apply -f manifests/node-executor.yaml
```

Optional components require their image sync first. On Linux, generate the YAML with private registry addresses already substituted:

```bash
./scripts/linux/Prepare-PrivateManifests.sh \
  --registry registry.example.com

kubectl apply -f generated-private-manifests/30-observability-stack.yaml
kubectl apply -f generated-private-manifests/40-grafana-observability.yaml
kubectl apply -f generated-private-manifests/50-ebpf-beyla.yaml
```

## 6. Verification

```bash
kubectl -n k8s-agent get pods -o wide
kubectl -n k8s-agent get svc
kubectl -n k8s-agent get configmap k8s-agent-config -o jsonpath='{.data.RANCHER_URL}'; echo
kubectl -n k8s-agent get configmap k8s-agent-config -o jsonpath='{.data.RANCHER_TOKEN}'; echo
kubectl -n k8s-agent get secret k8s-agent-oauth -o jsonpath='{.data.RANCHER_TOKEN}' | wc -c
```

The second token check must be empty; the Secret check should print a length greater than 1, but never decode or print the token.

Confirm only the production Deployment and Service remain; clean up legacy workloads through the change process after the new version verifies successfully:

```bash
kubectl -n k8s-agent get deploy,svc
```

The script finishes by making a read-only request to the new Rancher `/v3/clusters` from inside the API Pod using the token in the Secret; it only succeeds when the response is healthy.
