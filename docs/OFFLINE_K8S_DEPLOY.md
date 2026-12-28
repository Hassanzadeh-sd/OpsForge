# k8s-agent fully offline deployment guide (Linux AMD64)

This package targets Linux management machines with no internet access that can still reach the Kubernetes API, the internal Rancher, the internal model gateway and the private image registry. Images were prepared locally by the user and named `registry.example.com/<last two path segments>:tag`, so the ZIP contains only programs, charts, YAMLs, offline verification/push scripts and deployment guides, not the large image files.

The deployment never runs any public-internet `docker pull`. The real Rancher token, OAuth client ID, OAuth client secret, registry password and kubeconfigs are not in the ZIP.

## 1. ZIP contents

```text
charts/opsforge/                                  Core Helm chart
charts/opsforge/values-production.example.yaml   Production configuration
manifests/node-executor.yaml                   Node execution permission boundary
scripts/linux/Push-LocalImages.sh              Verify and push local images
scripts/linux/Deploy-K8sAgent.sh                Core deployment and verification
scripts/linux/Prepare-PrivateManifests.sh       Generate private-registry observability YAML
tools/linux-amd64/helm                         Helm 3 in the package (full ZIP only)
docs/OFFLINE_K8S_DEPLOY.md                   This guide
```

## 2. Prerequisites

- Linux AMD64。
- `kubectl` is installed and the kubeconfig points at the target cluster; Helm 3 is included in the full offline ZIP.
- Docker, `curl`, `openssl` and `base64` are installed.
- Can reach the Kubernetes API, the new Rancher, internal model/OAuth addresses and `registry.example.com`.
- `rwx-storage-class` supports `ReadWriteMany`.
- The images in the table below already exist in the local Docker.

| Order | Local and private registry image tags |
|---:|---|
| 1 | `registry.example.com/platform/opsforge:5.6.0` |
| 2 | `registry.example.com/platform/opsforge-node-exec:1.36` |
| 3 | `registry.example.com/google_containers/prometheus:v2.45.0` |
| 4 | `registry.example.com/kube-state-metrics/kube-state-metrics:v2.10.1` |
| 5 | `registry.example.com/grafana/loki:3.7.3` |
| 6 | `registry.example.com/grafana/tempo:2.10.5` |
| 7 | `registry.example.com/grafana/alloy:v1.16.1` |
| 8 | `registry.example.com/grafana/grafana:13.0.2` |
| 9 | `registry.example.com/grafana/beyla:3.24.0` |

The current production configuration uses an internal model gateway and external Langfuse, so no Ollama, PostgreSQL or local Langfuse images are needed.

## 3. Verify and extract

Upload the ZIP to a Linux management machine that can reach the target cluster and the private registry:

```bash
sha256sum k8s-agent-offline-linux-amd64-<version>.zip
unzip k8s-agent-offline-linux-amd64-<version>.zip
cd k8s-agent-offline-linux-amd64-<version>
chmod +x scripts/linux/*.sh
```

Confirm all private registry tags exist:

```bash
docker images --format '{{.Repository}}:{{.Tag}}' | \
  grep '^registry.example.com/' | sort
```

Spot-check image architectures; the push script later enforces each one again:

```bash
docker image inspect \
  registry.example.com/platform/opsforge:5.6.0 \
  --format '{{.Os}}/{{.Architecture}}'
```

## 4. Push local images into the intranet registry

The private registry requires authentication:

```bash
./scripts/linux/Push-LocalImages.sh \
  --registry registry.example.com \
  --image-namespace platform
```

The private registry needs no authentication:

```bash
./scripts/linux/Push-LocalImages.sh \
  --registry registry.example.com \
  --image-namespace platform \
  --skip-registry-login
```

The script strictly checks the 9 tags and the AMD64 architecture, then runs `docker push` in order without touching the public internet. Add `--core-only` if you deploy the core without the observability components.

If the private registry only offers HTTP, configure `registry.example.com` as a trusted HTTP/insecure registry in the current Docker and in the container runtime of every Kubernetes node. Merge existing configuration instead of overwriting it, then restart the matching Docker/containerd service.

## 5. Create the private registry auth Secret (only when the registry needs auth)

```bash
kubectl create namespace k8s-agent --dry-run=client -o yaml | kubectl apply -f -

kubectl -n k8s-agent create secret docker-registry regcred \
  --docker-server=registry.example.com \
  --docker-username='<username>' \
  --docker-password='<password>'
```

## 6. Confirm the production target

```bash
kubectl config current-context
kubectl get nodes -o custom-columns=NAME:.metadata.name,ARCH:.status.nodeInfo.architecture
kubectl get storageclass rwx-storage-class
getent hosts rancher.example.com
curl -k -I --connect-timeout 8 https://rancher.example.com/
```

What is accessed here is the intranet enterprise Rancher, not a public internet dependency.

## 7. Deploy the core services

First create Helm values unique to your environment from the redacted template. That file stays only on the offline management machine and must never be committed to Git; it contains only non-credential configuration such as internal endpoints, model names, namespaces and StorageClasses, never tokens, passwords, OAuth client secrets or kubeconfigs:

```bash
cp charts/opsforge/values-production.example.yaml private-values.yaml
chmod 600 private-values.yaml
vi private-values.yaml
```

Move every entry of the production ConfigMap except `RANCHER_TOKEN` and other credentials into the `config:` block of `private-values.yaml`. The `--rancher-url` below overrides `config.RANCHER_URL` in the values; the Rancher token and model OAuth credentials are read with echo hidden by the script and written into a Kubernetes Secret.

Private registry without authentication:

```bash
./scripts/linux/Deploy-K8sAgent.sh \
  --storage-class rwx-storage-class \
  --rancher-url https://rancher.example.com \
  --values ./private-values.yaml \
  --image-mode private \
  --registry registry.example.com \
  --image-namespace platform
```

The private registry requires authentication:

```bash
./scripts/linux/Deploy-K8sAgent.sh \
  --storage-class rwx-storage-class \
  --rancher-url https://rancher.example.com \
  --values ./private-values.yaml \
  --image-mode private \
  --registry registry.example.com \
  --image-namespace platform \
  --image-pull-secret regcred
```

At execution time, in order:

1. Shows the kubeconfig context and only continues after you type `DEPLOY`.
2. Hidden read of the new Rancher token.
3. Read the internal model gateway OAuth Client ID and read the Client Secret with echo hidden.
4. Create/update the Kubernetes Secret; the ConfigMap never stores tokens.
5. Deploy the API and Agents through Helm.
6. Apply `manifests/node-executor.yaml`; when the private registry needs auth, sync the dockerconfig Secret securely into the separate `opsforge-node-exec` namespace.
7. Wait for the workloads to become Ready and verify Rancher `/v3/clusters` read-only from inside the API Pod.

If the target cluster already has the right OAuth Secret, only update the Rancher token:

```bash
./scripts/linux/Deploy-K8sAgent.sh \
  --storage-class rwx-storage-class \
  --rancher-url https://rancher.example.com \
  --values ./private-values.yaml \
  --image-mode private \
  --registry registry.example.com \
  --image-namespace platform \
  --reuse-oauth-credentials
```

If the report says the old `k8s-agent-config` or `k8s-agent-sa` is not managed by the current Helm release, inspect the old resources first. After confirming adoption, append `--adopt-existing-resources` to the deploy command; the script generates a migration backup first.

## 8. Deploy observability components in order

Generate the YAML with two-segment private registry paths everywhere:

```bash
./scripts/linux/Prepare-PrivateManifests.sh \
  --registry registry.example.com \
  --image-namespace platform
```

Execute in order:

```bash
kubectl apply -f generated-private-manifests/30-observability-stack.yaml
kubectl apply -f generated-private-manifests/40-grafana-observability.yaml
kubectl apply -f generated-private-manifests/50-ebpf-beyla.yaml
```

Core resources are installed by Helm and the node execution boundary was applied by the deployment script. Do not re-apply the old `manifests/deployment.yaml` or `manifests/frontend.yaml`.

## 9. Verify the complete closed loop

```bash
kubectl -n k8s-agent get pods -o wide
kubectl -n k8s-agent get deploy,daemonset,svc,pvc
kubectl -n k8s-agent get events --sort-by=.lastTimestamp | tail -50

kubectl -n k8s-agent get configmap k8s-agent-config \
  -o jsonpath='{.data.RANCHER_URL}'; echo
kubectl -n k8s-agent get configmap k8s-agent-config \
  -o jsonpath='{.data.RANCHER_TOKEN}'; echo
kubectl -n k8s-agent get secret k8s-agent-oauth \
  -o jsonpath='{.data.RANCHER_TOKEN}' | wc -c
```

The ConfigMap token check must be empty and the Secret length must be greater than 1. Never decode or print the token.

Open the console from `http://<any node IP>:30080`, create a failing workload, and confirm in order: diagnosis, dynamic skill matching, step-by-step human approval, execution, Pod recovery and the post-change verification loop.
