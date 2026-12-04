# 7. Monitoring

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

Prometheus scraping the cluster, Cilium and Hubble; Grafana and Prometheus
at `grafana.kube.internal` and `prometheus.kube.internal`, Grafana's admin
login from SOPS; and the network as graphs as well as flows.

**Why:** later lessons decide things from metrics: Flagger promotes or rolls
back a canary on Hubble's HTTP metrics, and KEDA scales on Kafka lag.

```mermaid
flowchart LR
  sm["ServiceMonitors<br/>from any chart"] --> op["Prometheus Operator"]
  op -->|"writes scrape config"| prom["Prometheus"]
  prom -->|"scrape /metrics"| t1["cilium-agent :9962"]
  prom --> t2["hubble metrics :9965"]
  prom --> t3["node-exporter, kube-state-metrics,<br/>kubelet, podinfo..."]
  graf["Grafana"] -->|"PromQL"| prom
```

## 1. Concepts

**Prometheus** pulls metrics: every scrape interval it fetches `/metrics`
from each target and stores the samples. **Grafana** queries it and draws
dashboards. The **Prometheus Operator** runs Prometheus and finds targets
through custom resources, so a chart can ship "scrape me" alongside its app.

| Kind | Says |
| --- | --- |
| `Prometheus` | Run a Prometheus server, and which monitors and rules to pick up |
| `ServiceMonitor` | Scrape the endpoints behind Services matching these labels, on this port and path |
| `PodMonitor` | The same, selecting pods directly |
| `PrometheusRule` | Recording and alerting rules |

| Chart | Holds |
| --- | --- |
| `kube-prometheus-stack` | The operator, a Prometheus, Alertmanager, Grafana, node-exporter (node metrics) and kube-state-metrics (object state as metrics), plus dashboards and alerts for all of it |
| `prometheus-operator-crds` | Only the CRDs, so other charts (Cilium's, for its ServiceMonitors) can depend on them without waiting for the whole stack |

## 2. On EKS

The same chart, or Amazon Managed Service for Prometheus with Amazon Managed
Grafana, where an in-cluster agent writes to AWS instead of storing locally.
The control-plane targets disabled below exist on EKS only as what AWS
exposes. Prometheus has no login: there it stays internal or goes behind
auth, never on a public route.

## 3. Prerequisites

**In the cluster**

| Needs | From |
| --- | --- |
| Cilium managed by its HelmRelease | [Lesson 2](02-flux.md) |
| SOPS, for Grafana's login | [Lesson 5](05-sops.md) |
| The Discord Alert | [Lesson 6](06-flux-operator.md) |
| Roughly 2 GB of spare memory | `kubectl --context k3d-dev top nodes` |

**On your machine:** `kubectl`, `helm`, `flux`, `hubble`, `sops`, `openssl`,
`curl`, `jq`, and `sofka` or `k9s` ([lesson 0](00-tools.md)).

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Flux does the same from Git below.

By hand, the stack is two `helm` commands: the CRDs first, then the stack
with a base and a dev values file.

**Example only: don't run it**
```bash
helm --kube-context k3d-dev upgrade --install prometheus-operator-crds prometheus-operator-crds \
  --repo https://prometheus-community.github.io/helm-charts --version 32.0.1 \
  -n monitoring --create-namespace
helm --kube-context k3d-dev upgrade --install kube-prometheus-stack kube-prometheus-stack \
  --repo https://prometheus-community.github.io/helm-charts --version 92.10.1 \
  -n monitoring -f values-base.yaml -f values-dev.yaml
```

With Flux the order becomes `dependsOn`.

## 5. Configure

| Kind | Name | File |
| --- | --- | --- |
| Namespace | `monitoring` | `infrastructure/base/monitoring/namespace.yaml` |
| HelmRepository | `prometheus-community` | `infrastructure/base/monitoring/source.yaml` |
| HelmRelease | `prometheus-operator-crds` | `infrastructure/base/monitoring/crds.yaml` |
| HelmRelease | `kube-prometheus-stack` | `infrastructure/base/monitoring/release.yaml` |
| ConfigMap | `kube-prometheus-stack-values-base` | `infrastructure/base/monitoring/values.yaml` |
| ConfigMap | `kube-prometheus-stack-values-dev` | `infrastructure/dev/monitoring/values.yaml` |
| Secret, encrypted | `monitoring/grafana-admin` | `secrets/dev/monitoring-grafana-admin.yaml` |
| HTTPRoute | `grafana`, `prometheus` | `infrastructure/base/monitoring/route.yaml` |
| ConfigMap, changed | `kube-system/cilium-values-base` | `infrastructure/base/cilium/values.yaml` |
| HelmRelease, changed | `kube-system/cilium` | `infrastructure/base/cilium/release.yaml` |
| Alert, changed | `flux-system/discord` | `infrastructure/dev-config/flux/notifications.yaml` |
| ServiceMonitor | `podinfo/podinfo` | `apps/base/podinfo/monitor.yaml` |

### 5.1 The charts

**Change:** one HelmRepository for both charts, and HelmRelease
`kube-prometheus-stack` with `spec.dependsOn` on the CRDs release.

```bash
mkdir -p infrastructure/base/monitoring infrastructure/dev/monitoring
```

**Write `infrastructure/base/monitoring/namespace.yaml`**
```yaml
# infrastructure/base/monitoring/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: monitoring
```

**Write `infrastructure/base/monitoring/source.yaml`**
```yaml
# infrastructure/base/monitoring/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: prometheus-community
  namespace: monitoring
spec:
  interval: 1h
  url: https://prometheus-community.github.io/helm-charts
```

**Write `infrastructure/base/monitoring/crds.yaml`**
```yaml
# infrastructure/base/monitoring/crds.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: prometheus-operator-crds
  namespace: monitoring
spec:
  interval: 10m
  chart:
    spec:
      chart: prometheus-operator-crds
      version: 32.0.1
      sourceRef:
        kind: HelmRepository
        name: prometheus-community
```

**Write `infrastructure/base/monitoring/release.yaml`**
```yaml
# infrastructure/base/monitoring/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: kube-prometheus-stack
  namespace: monitoring
spec:
  interval: 10m
  dependsOn:
    - name: prometheus-operator-crds
  chart:
    spec:
      chart: kube-prometheus-stack
      version: 92.10.1
      sourceRef:
        kind: HelmRepository
        name: prometheus-community
  valuesFrom:
    - kind: ConfigMap
      name: kube-prometheus-stack-values-base
    - kind: ConfigMap
      name: kube-prometheus-stack-values-${CLUSTER_NAME}
```

### 5.2 The values

**Write `infrastructure/base/monitoring/values.yaml`**
```yaml
# infrastructure/base/monitoring/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: kube-prometheus-stack-values-base
  namespace: monitoring
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    crds:
      enabled: false        # the other release owns them
    prometheus:
      prometheusSpec:
        serviceMonitorSelectorNilUsesHelmValues: false
        podMonitorSelectorNilUsesHelmValues: false
    grafana:
      admin:
        existingSecret: grafana-admin   # step 5.3; keys admin-user, admin-password
```

**Write `infrastructure/dev/monitoring/values.yaml`**
```yaml
# infrastructure/dev/monitoring/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: kube-prometheus-stack-values-dev
  namespace: monitoring
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    kubeProxy:
      enabled: false        # there's no kube-proxy
    kubeEtcd:
      enabled: false        # k3s runs these in one process bound to localhost,
    kubeControllerManager:  # so their targets would only ever show as down
      enabled: false
    kubeScheduler:
      enabled: false
```

| Value | Why |
| --- | --- |
| `crds.enabled: false` | HelmRelease `prometheus-operator-crds` owns them |
| `serviceMonitorSelectorNilUsesHelmValues: false` | Prometheus picks up every ServiceMonitor, not only the chart's own |
| `podMonitorSelectorNilUsesHelmValues: false` | The same for PodMonitors |
| `grafana.admin.existingSecret` | Grafana reads the login from 5.3's Secret; the chart makes none |
| `kubeProxy`, `kubeEtcd`, `kubeControllerManager`, `kubeScheduler` off | Targets this cluster doesn't expose |

### 5.3 Grafana's admin login

**Problem:** without `existingSecret` the chart makes up a password and
keeps it in its own Secret, outside Git.

**Change:** a Secret generated straight into the encrypted file, so the
password is never on screen until needed.

```bash
f=secrets/dev/monitoring-grafana-admin.yaml
kubectl --context k3d-dev -n monitoring create secret generic grafana-admin \
  --from-literal=admin-user=admin \
  --from-literal=admin-password="$(openssl rand -base64 24)" \
  --dry-run=client -o yaml \
  | sops --config .sops.yaml encrypt --filename-override "$f" > "$f"
grep -c '^sops:' "$f"
```

Expected: `1`: encrypted. Lesson 5's Kustomization `secrets` applies it once
`infra-base` has made the `monitoring` namespace. Until then Grafana's pod
waits in `CreateContainerConfigError`, then starts by itself.

### 5.4 Routes for Grafana and Prometheus

**Change:** two HTTPRoutes on the `https` listener. Grafana's dashboards
read from Prometheus, but Prometheus's own UI is where to check what's
scraped and try PromQL. The wildcard certificate and ExternalDNS cover both
names.

**Write `infrastructure/base/monitoring/route.yaml`**
```yaml
# infrastructure/base/monitoring/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: grafana
  namespace: monitoring
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: https
  hostnames: ["grafana.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: kube-prometheus-stack-grafana
          port: 80
---
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: prometheus
  namespace: monitoring
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: https
  hostnames: ["prometheus.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: kube-prometheus-stack-prometheus
          port: 9090
```

### 5.5 Cilium's metrics

**Change:** Hubble metrics, Cilium agent and operator metrics, each with a
ServiceMonitor. In `cilium-values-base`, since they'd be wanted on EKS too.

**Replace `infrastructure/base/cilium/values.yaml`**

Before:
```yaml
# infrastructure/base/cilium/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: cilium-values-base
  namespace: kube-system
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    kubeProxyReplacement: true

    hubble:
      enabled: true
      relay:
        enabled: true
      ui:
        enabled: true

    bpf:
      monitorAggregation: none

    gatewayAPI:
      enabled: true
```

After:
```yaml
# infrastructure/base/cilium/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: cilium-values-base
  namespace: kube-system
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    kubeProxyReplacement: true

    hubble:
      enabled: true
      relay:
        enabled: true
      ui:
        enabled: true
      # ── new ──
      metrics:
        enabled:
          - dns
          - drop
          - tcp
          - flow
          - "httpV2:labelsContext=source_namespace,source_workload,destination_namespace,destination_workload"
        serviceMonitor:
          enabled: true
      # ── end new ──

    bpf:
      monitorAggregation: none

    gatewayAPI:
      enabled: true

    # ── new ──
    prometheus:
      enabled: true
      serviceMonitor:
        enabled: true
    operator:
      prometheus:
        enabled: true
        serviceMonitor:
          enabled: true
    # ── end new ──
```

`labelsContext` adds who-talked-to-whom labels to the HTTP metrics; lesson
10's canary checks need them. `bootstrap.sh` reads this ConfigMap too, and on
a new cluster leaves the ServiceMonitors off until the CRDs exist.

**Problem:** Cilium's chart won't render ServiceMonitors until their CRD
exists.

**Change:** HelmRelease `cilium` waits for `prometheus-operator-crds`.

**Replace `infrastructure/base/cilium/release.yaml`**

Before:
```yaml
# infrastructure/base/cilium/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: cilium
  namespace: kube-system
spec:
  interval: 10m
  chart:
    spec:
      chart: cilium
      version: 1.20.3
      sourceRef:
        kind: HelmRepository
        name: cilium
  valuesFrom:
    - kind: ConfigMap
      name: cilium-values-base
    - kind: ConfigMap
      name: cilium-values-${CLUSTER_NAME}
```

After:
```yaml
# infrastructure/base/cilium/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: cilium
  namespace: kube-system
spec:
  interval: 10m
  chart:
    spec:
      chart: cilium
      version: 1.20.3
      sourceRef:
        kind: HelmRepository
        name: cilium
  # ── new ──
  dependsOn:
    - name: prometheus-operator-crds
      namespace: monitoring
  # ── end new ──
  valuesFrom:
    - kind: ConfigMap
      name: cilium-values-base
    - kind: ConfigMap
      name: cilium-values-${CLUSTER_NAME}
```

### 5.6 Failures in monitoring to Discord

**Problem:** lesson 6's Alert only covers the namespaces it lists.

**Change:** two lines for `monitoring`.

**Replace `infrastructure/dev-config/flux/notifications.yaml`**

Before:
```yaml
# infrastructure/dev-config/flux/notifications.yaml
apiVersion: notification.toolkit.fluxcd.io/v1beta3
kind: Provider
metadata:
  name: discord
  namespace: flux-system
spec:
  type: discord
  username: flux-dev
  secretRef:
    name: discord-webhook
---
apiVersion: notification.toolkit.fluxcd.io/v1beta3
kind: Alert
metadata:
  name: discord
  namespace: flux-system
spec:
  providerRef:
    name: discord
  eventSeverity: error
  eventMetadata:
    cluster: dev
  eventSources:
    # No namespace: the Alert's own, flux-system
    - { kind: GitRepository, name: "*" }
    - { kind: Kustomization, name: "*" }
    - { kind: HelmRelease, name: "*" }
    - { kind: OCIRepository, name: "*" }
    - { kind: HelmRelease, name: "*", namespace: kube-system }
    - { kind: HelmRepository, name: "*", namespace: kube-system }
    - { kind: HelmRelease, name: "*", namespace: cert-manager }
    - { kind: OCIRepository, name: "*", namespace: cert-manager }
    - { kind: HelmRelease, name: "*", namespace: external-dns }
    - { kind: HelmRepository, name: "*", namespace: external-dns }
    - { kind: HelmRelease, name: "*", namespace: podinfo }
    - { kind: OCIRepository, name: "*", namespace: podinfo }
```

After:
```yaml
# infrastructure/dev-config/flux/notifications.yaml
apiVersion: notification.toolkit.fluxcd.io/v1beta3
kind: Provider
metadata:
  name: discord
  namespace: flux-system
spec:
  type: discord
  username: flux-dev
  secretRef:
    name: discord-webhook
---
apiVersion: notification.toolkit.fluxcd.io/v1beta3
kind: Alert
metadata:
  name: discord
  namespace: flux-system
spec:
  providerRef:
    name: discord
  eventSeverity: error
  eventMetadata:
    cluster: dev
  eventSources:
    # No namespace: the Alert's own, flux-system
    - { kind: GitRepository, name: "*" }
    - { kind: Kustomization, name: "*" }
    - { kind: HelmRelease, name: "*" }
    - { kind: OCIRepository, name: "*" }
    - { kind: HelmRelease, name: "*", namespace: kube-system }
    - { kind: HelmRepository, name: "*", namespace: kube-system }
    - { kind: HelmRelease, name: "*", namespace: cert-manager }
    - { kind: OCIRepository, name: "*", namespace: cert-manager }
    - { kind: HelmRelease, name: "*", namespace: external-dns }
    - { kind: HelmRepository, name: "*", namespace: external-dns }
    - { kind: HelmRelease, name: "*", namespace: podinfo }
    - { kind: OCIRepository, name: "*", namespace: podinfo }
    # ── new ──
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
    # ── end new ──
```

### 5.7 podinfo's ServiceMonitor

**Change:** scrape podinfo's own `/metrics`. It goes with podinfo, so it
leaves with podinfo in lesson 10. It's committed in 6.2, once the
ServiceMonitor CRD exists: before that, Kustomization `apps-base` can't
apply it.

**Write `apps/base/podinfo/monitor.yaml`**
```yaml
# apps/base/podinfo/monitor.yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: podinfo
  namespace: podinfo
spec:
  selector:
    matchLabels:
      app.kubernetes.io/name: podinfo
  endpoints:
    - port: http
      path: /metrics
      interval: 15s
```

## 6. Deploy

### 6.1 The stack

```bash
git add infrastructure/ secrets/
git commit -m "Monitoring with Flux"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get helmreleases -A -w
```

Expected: `prometheus-operator-crds`, then `kube-prometheus-stack` and an
upgraded `cilium`, all Ready.

sofka / k9s: `ctrl-z` on `:helmreleases all` leaves only the ones not
ready.

### 6.2 podinfo's ServiceMonitor

```bash
git add apps/base/podinfo/monitor.yaml
git commit -m "podinfo: ServiceMonitor"
git push
flux --context k3d-dev reconcile kustomization apps-base --with-source
```

## 7. Verify

| UI | Log in | Expected |
| --- | --- | --- |
| <https://grafana.kube.internal> | `admin`, password from `grafana-admin` | Dashboards load; "Node Exporter / Nodes" has data |
| <https://prometheus.kube.internal/targets> | None | `cilium-agent`, `cilium-operator`, `hubble` and, within a minute, `podinfo` are `UP` |

The password:

```bash
kubectl --context k3d-dev -n monitoring get secret grafana-admin \
  -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

sofka / k9s: `:secrets monitoring`, `x` on `grafana-admin`.

What Prometheus scrapes, from the command line:

```bash
kubectl --context k3d-dev get servicemonitors -A
curl -s 'https://prometheus.kube.internal/api/v1/targets?state=active' \
  | jq -r '.data.activeTargets[].scrapePool' | sort -u
```

sofka / k9s: `:servicemonitors all`

In Prometheus, query `rate(http_requests_total{namespace="podinfo"}[1m])`
while you `curl https://podinfo.kube.internal/`.

## 8. Experiment

Each row is one commit, then its revert. Try any you like.

| Change | File | Result |
| --- | --- | --- |
| ServiceMonitor `selector.matchLabels` `app.kubernetes.io/name: nope` | `apps/base/podinfo/monitor.yaml` | The target is gone within a minute and nothing errors: kustomize-controller applied a valid object, Prometheus matched nothing. |
| `prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues: true` | `infrastructure/base/monitoring/values.yaml` | Only the chart's own ServiceMonitors are scraped; podinfo's and Cilium's are ignored. |
| A new `admin-password`: rerun 5.3's block, push | `secrets/dev/monitoring-grafana-admin.yaml` | The Secret changes, Grafana doesn't: it read the password into an environment variable at start. `kubectl --context k3d-dev -n monitoring rollout restart deployment kube-prometheus-stack-grafana` picks it up. No revert needed. |
| Endpoint `interval: 5s` | `apps/base/podinfo/monitor.yaml` | Smoother graphs, three times the samples. |

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Another chart's ServiceMonitors are ignored | Prometheus only selects the chart's own unless `*SelectorNilUsesHelmValues: false` | Keep 5.2's base values |
| HelmRelease `cilium` fails to render ServiceMonitors | The CRD doesn't exist yet | Its `dependsOn` from 5.5. A sofka extra ([lesson 0](00-tools.md)): `:gitops` on the HelmRelease shows the edge and whether it's met |
| No `hubble_http*` series for some traffic | `httpV2` only covers traffic Cilium parses at L7: through the Gateway, or pods with an L7 CiliumNetworkPolicy | Send the traffic through the Gateway |
| A new Grafana password doesn't work | Grafana reads its login from environment variables once at start; nothing restarts it (Reloader would) | Restart the Deployment. Here Grafana has no persistent storage, so a restart recreates the admin user; with persistence, use `grafana cli admin reset-admin-password` |
| Grafana's pod in `CreateContainerConfigError` | Secret `grafana-admin` isn't applied yet | Wait for Kustomization `secrets` |
| `kubeEtcd`, `kubeScheduler` targets missing | Disabled in 5.2: k3s binds them to localhost | Scraping them needs bind-address flags on the server: a dotfiles change, and a cluster rebuild |

> [!WARNING]
> Upgrading `prometheus-operator-crds` across a major version can need manual
> steps; read the chart's upgrade notes first.

## 10. Exercises

1. Find node CPU in Grafana's "Node Exporter / Nodes" dashboard, then the
   same number with PromQL.
2. Dashboards for Cilium: the chart can ship them as ConfigMaps for
   Grafana's sidecar (`dashboards.enabled`, `operator.dashboards.enabled`,
   `hubble.metrics.dashboards.enabled`), or import them by ID from the
   Cilium docs.
3. Generate traffic through the Gateway and find it in the Hubble dashboard:
   status codes, latency.
4. Harder: drop traffic on purpose with a NetworkPolicy and find the same
   drop in `hubble observe`, in `hubble_drop_total` and in Grafana.

## 11. Summary

- kube-prometheus-stack runs Prometheus, Grafana and the exporters; its CRDs
  come from a separate HelmRelease other charts can depend on.
- Prometheus picks up every ServiceMonitor; Cilium, Hubble and podinfo ship
  theirs.
- Grafana's login is a SOPS Secret; both UIs are on the HTTPS Gateway.
- [Lesson 8](08-registry.md) mirrors images into the local registry.

**Further reading**

- [Prometheus Operator: getting started](https://prometheus-operator.dev/docs/developer/getting-started/)
- [kube-prometheus-stack chart](https://github.com/prometheus-community/helm-charts/tree/main/charts/kube-prometheus-stack)
- [Cilium metrics](https://docs.cilium.io/en/stable/observability/metrics/)
