# Argo Rollouts canary releases and the SRE gate

## 1. What this implementation solves

OpsForge's standard Deployment release no longer changes all replicas at once. The release plan first computes the allowed canary ceiling with the blast radius algorithm, then Argo Rollouts executes the real canary in Kubernetes:

```text
Human-approved release
  → Create the AnalysisTemplate and the workloadRef Rollout
  → Wait for the original Deployment to become a healthy stableRS
  → Write the new Pod template
  → setWeight(small batch)
  → AnalysisRun reads live SLO/Prometheus
  → Only then enter the next batch
  → Unlimited pause at the algorithm cap
  → Full promotion after a second human approval
```

When any batch violates a hard SLI or the error budget, Argo automatically restores the stableRS. OpsForge then also restores the source Deployment's Pod template to the stableRS template, so the declared state never keeps the failed version. The rollback is only complete when both the running replicas and the source declared state are restored.

## 2. SRE constraints

- Canary weights come from the existing release risk and blast radius algorithms, never hardcoded in the frontend.
- The minimum replica weight granularity is one Pod. If a single Pod already exceeds the algorithm-approved maximum blast radius, the release is blocked with a scale-up hint. For example, a 10% maximum canary needs at least 10 replicas.
- Every `setWeight` step has its own AnalysisRun, not a single check at the end.
- Default requires Prometheus error rates; missing, stale, malformed or unreachable metrics count as "inconclusive" and are never treated as passed.
- Error budget freezes, error rates above twice the threshold and P99 above 1.5 times trigger hard failure and automatic rollback.
- Reaching the canary cap only means `canary_validated`, not release success. Full promotion is a new high-risk action and needs the user's confirmation again.
- `failureLimit=0` and `inconclusiveLimit=0` mean the first failed or inconclusive measurement immediately stops the rollout.
- `maxUnavailable=0`, `maxSurge=1`, with preferred anti-affinity to reduce correlated same-node failures.

StatefulSet, DaemonSet and emergency changes temporarily keep the original controlled rolling flow; the real Argo canary currently applies to existing Deployments only. Clusters without a Rancher or web kubeconfig execution surface are not pretended to be supported.

## 3. Install the controller

The version is pinned to Argo Rollouts `v1.9.1`. The default domestic image locks both tag and digest:

```text
quay.m.daocloud.io/argoproj/argo-rollouts:v1.9.1@sha256:15c0d41f2c69a382d4399bcb28ed4f03ee9f58b56cfc9e6cd55bcbf0f311c06d
```

Online installation:

```bash
chmod +x deploy/argo-rollouts/install-domestic.sh
deploy/argo-rollouts/install-domestic.sh
```

When the control node cannot reach GitHub, place the official `install.yaml` on the machine first:

```bash
ARGO_ROLLOUTS_INSTALL_MANIFEST=./argo-rollouts-v1.9.1-install.yaml \
  deploy/argo-rollouts/install-domestic.sh
```

For a fully offline setup, sync images into the enterprise registry first:

```bash
docker pull quay.m.daocloud.io/argoproj/argo-rollouts:v1.9.1
docker tag \
  quay.m.daocloud.io/argoproj/argo-rollouts:v1.9.1 \
  registry.example.com/platform/argo-rollouts:v1.9.1
docker push registry.example.com/platform/argo-rollouts:v1.9.1

ARGO_ROLLOUTS_INSTALL_MANIFEST=./argo-rollouts-v1.9.1-install.yaml \
ARGO_ROLLOUTS_IMAGE=registry.example.com/platform/argo-rollouts:v1.9.1 \
  deploy/argo-rollouts/install-domestic.sh
```

## 4. Deploy an OpsForge change

The Helm chart and native RBAC already include the following:

- Create, read and update Rollouts, AnalysisTemplates and AnalysisRuns;
- patch `rollouts/status` to submit a human promotion or abort;
- Read the stable ReplicaSet;
- patch the source Deployment to complete the declarative rollback.

Apply updates:

```bash
kubectl apply -f manifests/rbac.yaml
kubectl apply -f manifests/deployment.yaml
```

Helm：

```bash
helm upgrade --install opsforge ./charts/opsforge \
  --namespace k8s-agent \
  --create-namespace \
  -f charts/opsforge/values-production.example.yaml
```

AnalysisRun calls back into OpsForge from the namespace where the Argo controller runs, so the address must be an FQDN resolvable across namespaces, for example:

```text
http://k8s-agent-api.k8s-agent.svc.cluster.local:8080
```

The chart generates this FQDN automatically from the Helm release name and namespace.

## 5. Production configuration

```yaml
data:
  GRAY_RELEASE_ENABLED: "true"
  GRAY_RELEASE_BASELINE_TIMEOUT_SECONDS: "180"
  GRAY_RELEASE_CHANGE_TIMEOUT_SECONDS: "240"
  GRAY_RELEASE_VERIFY_TIMEOUT_SECONDS: "3600"
  GRAY_RELEASE_REQUIRE_PROMETHEUS: "true"
  GRAY_RELEASE_DEFAULT_ERROR_RATE_PROMQL: |
    sum(rate(http_requests_total{service="{service}",status=~"5.."}[5m]))
    /
    clamp_min(sum(rate(http_requests_total{service="{service}"}[5m])), 0.000001)
  GRAY_RELEASE_DEFAULT_P99_LATENCY_PROMQL: |
    histogram_quantile(
      0.99,
      sum by (le) (rate(http_request_duration_seconds_bucket{service="{service}"}[5m]))
    ) * 1000
```

Available placeholders are `{service}`, `{namespace}`, `{workload}` and `{cluster}`. When business metric names differ, fill the PromQL for the release in the release UI or set organization-level default queries in the production ConfigMap.

## 6. State semantics

| State | Meaning | Release successful? |
|---|---|---|
| `canary_running` | Batches are being released and analyzed | No |
| `canary_validated` | Passed within the algorithmic cap; waiting for human promotion | No |
| `analysis_inconclusive` | Metrics missing or inconclusive; stop expanding | No |
| `degraded` | Analysis or Workload health failed | No |
| `rolled_back` | stableRS and the source Deployment template are both restored | No, the release was aborted |
| `fully_promoted` | The new stableRS and the desired Ready/Available replicas fully converged | Yes |

## 7. Verification

Unit tests:

```bash
.venv/bin/python -m pytest -q \
  tests/test_progressive_delivery.py \
  tests/test_cluster_registry.py \
  tests/test_slo_and_execution.py
```

Real K3s/Argo controller testing:

```bash
.venv/bin/python tests/e2e/run_argo_progressive_delivery.py \
  --kubeconfig /path/to/kubeconfig
```

That test directly calls the executor and recovery verifier used by the console and verifies:

1. After a successful 10% canary, execution stops at the human approval point;
2. `rollouts/status` converges fully after human promotion;
3. AnalysisRun hard failures automatically restore the stableRS;
4. The source Deployment template restores to the previous stable version.
