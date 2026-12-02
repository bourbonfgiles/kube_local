# 7. Monitoring

> You end up with: Prometheus scraping the cluster, Cilium and Hubble, and
> Grafana and Prometheus at `grafana.kube.internal` and
> `prometheus.kube.internal`, Grafana's admin login from SOPS, with the
> network as graphs as well as flows.

## What it is

**Prometheus** pulls metrics: every scrape interval it fetches `/metrics` from
each target and stores the samples. **Grafana** queries it and draws
dashboards. The **Prometheus Operator** runs Prometheus for you and finds
targets through custom resources, so a chart can ship "scrape me" alongside
its app.

| Kind | Says |
| --- | --- |
| `Prometheus` | Run a Prometheus server, and which monitors and rules to pick up |
| `ServiceMonitor` | Scrape the endpoints behind Services matching these labels, on this port and path |
| `PodMonitor` | The same, selecting pods directly |
| `PrometheusRule` | Recording and alerting rules |

**kube-prometheus-stack** is one chart with the operator, a `Prometheus`,
Alertmanager, Grafana, node-exporter (node metrics) and kube-state-metrics
(object state as metrics), plus dashboards and alerts for all of it.

```mermaid
flowchart LR
  sm["ServiceMonitors<br/>from any chart"] --> op["Prometheus Operator"]
  op -->|"writes scrape config"| prom["Prometheus"]
  prom -->|"scrape /metrics"| t1["cilium-agent :9962"]
  prom --> t2["hubble metrics :9965"]
  prom --> t3["node-exporter, kube-state-metrics,<br/>kubelet, podinfo..."]
  graf["Grafana"] -->|"PromQL"| prom
```

The CRDs come in their own small chart, `prometheus-operator-crds`, so other
charts (Cilium's, for its `ServiceMonitor`s) can depend on them without
waiting for the whole stack.

## On EKS

The same chart, or Amazon Managed Service for Prometheus with Amazon Managed
Grafana, where an in-cluster agent writes to AWS instead of storing locally.
The control-plane targets disabled below exist on EKS only as what AWS
exposes. Prometheus has no login: there it stays internal or goes behind
auth, never on a public route.

## Requirements

**In the cluster**: lessons 0 to 6 done. Cilium's metrics are turned on
through the HelmRelease lesson 2 handed to Flux. Grafana's login comes from
SOPS (lesson 5). Roughly 2 GB of spare memory.

**On your machine**: `kubectl`, `helm`, `flux`, `hubble`, `sops`, `openssl`,
and `sofka` or `k9s` ([lesson 0](00-tools.md)).

## By hand, for comparison

> [!NOTE]
> Read this, don't run it. Flux does the same from Git below.

By hand, the stack is two `helm` commands: the CRDs first, then the stack
with a base and a dev values file.

**Example only: don't run it**
```sh
helm --kube-context k3d-dev upgrade --install prometheus-operator-crds prometheus-operator-crds \
  --repo https://prometheus-community.github.io/helm-charts --version 32.0.1 \
  -n monitoring --create-namespace
helm --kube-context k3d-dev upgrade --install kube-prometheus-stack kube-prometheus-stack \
  --repo https://prometheus-community.github.io/helm-charts --version 92.10.1 \
  -n monitoring -f values-base.yaml -f values-dev.yaml
```

With Flux the order becomes `dependsOn`.

## Install with Flux

| Kind | Name | File |
| --- | --- | --- |
| Namespace | `monitoring` | `~/repos/personal/kube_local/infrastructure/base/monitoring/namespace.yaml` |
| HelmRepository | `prometheus-community` | `~/repos/personal/kube_local/infrastructure/base/monitoring/source.yaml` |
| HelmRelease | `prometheus-operator-crds` | `~/repos/personal/kube_local/infrastructure/base/monitoring/crds.yaml` |
| HelmRelease | `kube-prometheus-stack` | `~/repos/personal/kube_local/infrastructure/base/monitoring/release.yaml` |
| ConfigMap | `kube-prometheus-stack-values-base` | `~/repos/personal/kube_local/infrastructure/base/monitoring/values.yaml` |
| ConfigMap | `kube-prometheus-stack-values-dev` | `~/repos/personal/kube_local/infrastructure/dev/monitoring/values.yaml` |
| Secret, encrypted | `monitoring/grafana-admin` | `~/repos/personal/kube_local/secrets/dev/monitoring-grafana-admin.yaml` |
| ServiceMonitor | `podinfo/podinfo` | `~/repos/personal/kube_local/apps/base/podinfo/monitor.yaml` |
| HTTPRoute | `grafana`, `prometheus` | `~/repos/personal/kube_local/infrastructure/base/monitoring/route.yaml` |
| ConfigMap, changed | `kube-system/cilium-values-base` | `~/repos/personal/kube_local/infrastructure/base/cilium/values.yaml` |
| HelmRelease, changed | `kube-system/cilium` | `~/repos/personal/kube_local/infrastructure/base/cilium/release.yaml` |
| Alert, changed | `flux-system/discord` | `~/repos/personal/kube_local/infrastructure/dev-config/flux/notifications.yaml` |

### 1. The charts

One HelmRepository for both charts. The stack waits for the CRDs release.

```sh
mkdir -p ~/repos/personal/kube_local/infrastructure/base/monitoring ~/repos/personal/kube_local/infrastructure/dev/monitoring
```

**Write `~/repos/personal/kube_local/infrastructure/base/monitoring/namespace.yaml`**
```yaml
# ~/repos/personal/kube_local/infrastructure/base/monitoring/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: monitoring
```

**Write `~/repos/personal/kube_local/infrastructure/base/monitoring/source.yaml`**
```yaml
# ~/repos/personal/kube_local/infrastructure/base/monitoring/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: prometheus-community
  namespace: monitoring
spec:
  interval: 1h
  url: https://prometheus-community.github.io/helm-charts
```

**Write `~/repos/personal/kube_local/infrastructure/base/monitoring/crds.yaml`**
```yaml
# ~/repos/personal/kube_local/infrastructure/base/monitoring/crds.yaml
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

**Write `~/repos/personal/kube_local/infrastructure/base/monitoring/release.yaml`**
```yaml
# ~/repos/personal/kube_local/infrastructure/base/monitoring/release.yaml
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

**Write `~/repos/personal/kube_local/infrastructure/base/monitoring/values.yaml`**
```yaml
# ~/repos/personal/kube_local/infrastructure/base/monitoring/values.yaml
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
        existingSecret: grafana-admin   # step 2; keys admin-user, admin-password
```

**Write `~/repos/personal/kube_local/infrastructure/dev/monitoring/values.yaml`**
```yaml
# ~/repos/personal/kube_local/infrastructure/dev/monitoring/values.yaml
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

### 2. Grafana's admin login

Without `existingSecret` the chart makes up a password and keeps it in its own
Secret. With it, the chart makes no Secret and Grafana reads yours. The
password is generated straight into the encrypted file, so you never see it
until you need it:

```sh
f=~/repos/personal/kube_local/secrets/dev/monitoring-grafana-admin.yaml
kubectl --context k3d-dev -n monitoring create secret generic grafana-admin \
  --from-literal=admin-user=admin \
  --from-literal=admin-password="$(openssl rand -base64 24)" \
  --dry-run=client -o yaml \
  | sops --config ~/repos/personal/kube_local/.sops.yaml encrypt --filename-override "$f" > "$f"
grep -c '^sops:' "$f"
```

`1`: encrypted. Lesson 5's `secrets` Kustomization applies it once `infra-base`
has made the `monitoring` namespace. Until then Grafana's pod waits in
`CreateContainerConfigError`, then starts by itself.

### 3. Routes for Grafana and Prometheus

**Write `~/repos/personal/kube_local/infrastructure/base/monitoring/route.yaml`**
```yaml
# ~/repos/personal/kube_local/infrastructure/base/monitoring/route.yaml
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

Grafana's dashboards read from Prometheus, but its own UI is where you check
what's scraped and try PromQL. The wildcard certificate and ExternalDNS cover
both names. `sectionName: https` keeps them off the `http` listener, where the
redirect sends them (lesson 4).

### 4. Cilium's metrics

In `cilium-values-base`, since you'd want these on EKS too:

**Replace `~/repos/personal/kube_local/infrastructure/base/cilium/values.yaml`**

Before:
```yaml
# ~/repos/personal/kube_local/infrastructure/base/cilium/values.yaml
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
# ~/repos/personal/kube_local/infrastructure/base/cilium/values.yaml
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
a new cluster leaves the ServiceMonitors off until the CRDs exist. And make
Cilium wait for the CRDs:

**Replace `~/repos/personal/kube_local/infrastructure/base/cilium/release.yaml`**

Before:
```yaml
# ~/repos/personal/kube_local/infrastructure/base/cilium/release.yaml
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
# ~/repos/personal/kube_local/infrastructure/base/cilium/release.yaml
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

### 5. Failures in monitoring to Discord

Lesson 6's Alert only covers the namespaces it lists. Two new lines for
`monitoring`:

**Replace `~/repos/personal/kube_local/infrastructure/dev-config/flux/notifications.yaml`**

Before:
```yaml
# ~/repos/personal/kube_local/infrastructure/dev-config/flux/notifications.yaml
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
# ~/repos/personal/kube_local/infrastructure/dev-config/flux/notifications.yaml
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

### 6. Push and watch

```sh
git -C ~/repos/personal/kube_local add ~/repos/personal/kube_local/infrastructure/ ~/repos/personal/kube_local/secrets/
git -C ~/repos/personal/kube_local commit -m "Monitoring with Flux"
git -C ~/repos/personal/kube_local push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get helmreleases -A -w
```

sofka / k9s: `ctrl-z` on
`:helmreleases all` leaves only the ones not ready.

### 7. Look at it

| UI | Log in | Check |
| --- | --- | --- |
| <https://grafana.kube.internal> | `admin`, password from `grafana-admin` | Dashboards load; "Node Exporter / Nodes" has data |
| <https://prometheus.kube.internal/targets> | None | `cilium-agent`, `cilium-operator` and `hubble` are `UP` |

The password: `:secrets monitoring`, `x` on `grafana-admin`, or

```sh
kubectl --context k3d-dev -n monitoring get secret grafana-admin \
  -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

### 8. Your own ServiceMonitor

podinfo serves Prometheus metrics on its HTTP port. Scrape it. It goes with
podinfo, so it leaves with podinfo in lesson 10:

**Write `~/repos/personal/kube_local/apps/base/podinfo/monitor.yaml`**
```yaml
# ~/repos/personal/kube_local/apps/base/podinfo/monitor.yaml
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

```sh
git -C ~/repos/personal/kube_local add ~/repos/personal/kube_local/apps/base/podinfo/monitor.yaml
git -C ~/repos/personal/kube_local commit -m "podinfo: ServiceMonitor"
git -C ~/repos/personal/kube_local push
flux --context k3d-dev reconcile kustomization apps-base --with-source
```

Within a minute `podinfo` is on <https://prometheus.kube.internal/targets>. In Prometheus, query
`rate(http_requests_total{namespace="podinfo"}[1m])` while you `curl` it.

`kubectl --context k3d-dev get servicemonitors -A` lists what Prometheus can
pick up. sofka / k9s: `:servicemonitors all`

## Iterate

This lists what Prometheus scrapes:

```sh
curl -s 'https://prometheus.kube.internal/api/v1/targets?state=active' \
  | jq -r '.data.activeTargets[].scrapePool' | sort -u
```

### Changes worth knowing

Each row is one commit, then its revert. What happens is the point; try any you like.

| Change | File | What happens |
| --- | --- | --- |
| ServiceMonitor `selector.matchLabels` `app.kubernetes.io/name: nope` | `~/repos/personal/kube_local/apps/base/podinfo/monitor.yaml` | The target is gone within a minute and nothing errors: Flux applied a valid object, Prometheus matched nothing. |
| `prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues: true` | `~/repos/personal/kube_local/infrastructure/base/monitoring/values.yaml` | Only the chart's own ServiceMonitors are scraped; podinfo's and Cilium's are ignored. |
| A new `admin-password`: rerun step 2's block, push | `~/repos/personal/kube_local/secrets/dev/monitoring-grafana-admin.yaml` | The Secret changes, Grafana doesn't: it read the password into an environment variable at start. `kubectl --context k3d-dev -n monitoring rollout restart deployment kube-prometheus-stack-grafana` picks it up. No revert needed |
| Endpoint `interval: 5s` | `~/repos/personal/kube_local/apps/base/podinfo/monitor.yaml` | Smoother graphs, three times the samples. |

## Exercises

1. Find node CPU in Grafana's "Node Exporter / Nodes" dashboard, then the same
   number with PromQL.
2. Dashboards for Cilium: the chart can ship them as ConfigMaps for Grafana's
   sidecar (`dashboards.enabled`, `operator.dashboards.enabled`,
   `hubble.metrics.dashboards.enabled`), or import them by ID from the Cilium
   docs.
3. Generate traffic through the Gateway and find it in the Hubble dashboard:
   status codes, latency.
4. Harder: drop traffic on purpose with a NetworkPolicy and find the same drop
   in `hubble observe`, in `hubble_drop_total` and in Grafana.

## Where it gets hard

- Without the selector settings, Prometheus only scrapes the chart's own
  ServiceMonitors, and every other chart's are silently ignored.
- Cilium's chart refuses to render ServiceMonitors until their CRD exists.
  That's what its `dependsOn` is for. A sofka extra
  ([lesson 0](00-tools.md)): `:gitops` on the `cilium` HelmRelease shows the
  edge and whether it's met.
- HTTP metrics (`httpV2`) only exist for traffic Cilium parses at L7: traffic
  through the Gateway, or pods with an L7 CiliumNetworkPolicy.
- Grafana takes its admin login from environment variables, read once at
  start. A new password in Git needs a pod restart; nothing restarts it for
  you (Reloader would). Here Grafana has no persistent storage, so a restart
  recreates the admin user. With persistence on, Grafana keeps the user it
  first made, and the password is reset with `grafana cli admin
  reset-admin-password` instead.
- Upgrading `prometheus-operator-crds` across a major version can need manual
  steps; read the chart's upgrade notes first.
- Scraping the k3s control plane needs bind-address flags on the server: a
  dotfiles change, and a cluster rebuild.

## Links

- <https://prometheus-operator.dev/docs/developer/getting-started/>
- <https://github.com/prometheus-community/helm-charts/tree/main/charts/kube-prometheus-stack>
- <https://docs.cilium.io/en/stable/observability/metrics/>
