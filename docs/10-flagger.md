# 10. Progressive delivery with Flagger

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

A new podinfo version taking 10%, then 20%... of traffic through the
Gateway, promoted if healthy and rolled back if not. With refresher 9, a
mirrored tag becomes a canary release with no hands involved.

**A release reaches a slice of traffic first, and metrics decide if it goes further.**

**Why:** a bad release reaches a slice of traffic and is rolled back on
metrics, instead of reaching everyone at once.

![Flagger creates podinfo-primary, a change starts a canary, each step checks metrics and adds weight, then it promotes at maxWeight or rolls back after threshold failures](images/10-flagger.svg)

## 1. Concepts

Flagger is a controller from the Flux project. A Canary points at a
Deployment, and from then on Flagger owns how changes to it reach traffic:

1. On the first run it copies the Deployment to `<name>-primary`, creates
   Services `<name>`, `<name>-primary` and `<name>-canary`, and an HTTPRoute
   sending everything to primary. The original Deployment is scaled to zero.
2. When the pod template changes (a new image tag, a new value), Flagger
   scales the original Deployment back up as the canary and shifts route
   weight to it in steps.
3. At each step it runs **webhooks** (load tests, smoke tests) and checks
   **metrics** against thresholds. Too many failures and it rolls back.
4. At `maxWeight` it copies the canary's spec to primary, sends all traffic
   there, and scales the canary to zero again.

| Kind | Says |
| --- | --- |
| `Canary` | Which Deployment, which Gateway and hostname, and the analysis: interval, steps, threshold, webhooks, metrics |
| `MetricTemplate` | A Prometheus query returning one number, such as the canary's error rate |

Flagger's Helm repository, `https://flagger.app`, publishes more than the
controller. One HelmRepository serves both charts this refresher installs:

| Chart | Installs | Here |
| --- | --- | --- |
| `flagger` | The controller, in `flagger-system` | Yes |
| `loadtester` | The **loadtester**: Flagger's own image (`ghcr.io/fluxcd/flagger-loadtester`), running `hey` or `ghz` when a webhook calls it, so there's traffic to measure | Yes, in `podinfo` |
| `grafana` | A Grafana with Flagger dashboards | No: refresher 7's Grafana |
| `podinfo` | The demo app | No: refresher 2's OCIRepository, upstream's own chart |

The loadtester is not a separate project: it is built and released from
Flagger's own repository, with its own version (`0.39.0` next to Flagger's
`1.45.0`), so it gets its own pin in 5.2.

### Which to use, and when

Flagger doesn't replace Cilium's routing, it drives it: Flagger writes the
HTTPRoute, and Cilium's Gateway matches the headers and splits the traffic.
**If the routing is permanent, write the HTTPRoute yourself. If it exists to
release a version, use a Canary.**

| Use case | Use | Set by |
| --- | --- | --- |
| Permanent routing: a path, header or hostname to a different Service | Cilium alone | Your own HTTPRoute ([refresher 1](01-cilium.md), 5.4 to 5.6) |
| Release to a growing share of all traffic, judged on metrics | Flagger canary | `analysis.stepWeight` and `maxWeight` (this refresher) |
| The same, but a user who reaches the new version stays on it | Flagger canary with session affinity | Adds `analysis.sessionAffinity` |
| Release to chosen users first: testers, one browser, a cookie | Flagger A/B testing | `analysis.match` and `iterations` |
| Two versions mustn't share live traffic: test the new one, then switch | Flagger blue/green | `analysis.iterations`, no `match` |
| Find out which version users prefer | Feature flags and analytics, not a rollout | The app, such as `flagd` in [refresher 11](11-otel-demo.md) |

> [!IMPORTANT]
> One owner per route. Flagger rewrites the HTTPRoute it generates, so a
> hand-written one for the same hostname conflicts with it. That's why 5.6
> deletes podinfo's `route.yaml`.

Flagger's A/B testing is still a release: it asks whether the new version is
healthy for the matched users, then promotes it to everyone.

## 2. On EKS

The same, against whatever implements Gateway API there (Cilium, or the AWS
Load Balancer Controller). Argo Rollouts is the Argo-world equivalent.

## 3. Prerequisites

![Prerequisites: the HTTPS Gateway (refresher 4), Prometheus with Hubble HTTP metrics (refresher 7), podinfo from the mirror with image automation (refreshers 8 and 9); kubectl, helm, flux, curl, jq, sofka or k9s](images/10-prerequisites.svg)

From [refresher 4](04-cert-manager.md), [refresher 7](07-monitoring.md), [refresher 8](08-registry.md) and [refresher 9](09-image-promotion.md); tools from [refresher 0](00-tools.md). Check them:

```bash
kubectl --context k3d-dev get helmreleases -n monitoring
flux --context k3d-dev get images all -n podinfo
```

Expected: the monitoring HelmReleases Ready, and the image objects Ready on `6.7.1`.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Below, every release is a Git commit and Flagger
> does the rolling out.

By hand, Flagger and its loadtester are two `helm` commands against the same
repository (`--repo https://flagger.app`), and a release is
a `helm upgrade` you watch yourself:

**Example only: don't run it**
```bash
helm --kube-context k3d-dev upgrade --install flagger flagger --repo https://flagger.app \
  --version 1.45.0 -n flagger-system --create-namespace -f values.yaml
helm --kube-context k3d-dev upgrade --install loadtester loadtester --repo https://flagger.app \
  --version 0.39.0 -n podinfo
kubectl --context k3d-dev apply -f canary.yaml
helm --kube-context k3d-dev upgrade podinfo oci://ghcr.io/stefanprodan/charts/podinfo \
  -n podinfo --reuse-values --set image.tag=6.7.1
```

## 5. Configure and deploy

For the real podinfo, so refresher 9's commits become canaries.

| Kind | Name | File | Change |
| --- | --- | --- | --- |
| Namespace | `flagger-system` | `infrastructure/base/flagger/namespace.yaml` | New |
| HelmRepository | `flagger` | `infrastructure/base/flagger/source.yaml` | New |
| HelmRelease | `flagger` | `infrastructure/base/flagger/release.yaml` | New |
| ConfigMap | `flagger-values-base` | `infrastructure/base/flagger/values.yaml` | New |
| Alert | `flux-system/discord` | `infrastructure/dev-config/flux/notifications.yaml` | Adds `flagger-system` |
| HelmRelease | `podinfo/loadtester` | `apps/base/podinfo/loadtester.yaml` | New |
| Canary | `podinfo/podinfo` | `apps/base/podinfo/canary.yaml` | New |
| ConfigMap | `podinfo-values-base` | `apps/base/podinfo/values.yaml` | `service.enabled: false` |
| HelmRelease | `podinfo` | `apps/base/podinfo/release.yaml` | Drift detection ignores replicas |
| HTTPRoute | `podinfo/podinfo` | `apps/base/podinfo/route.yaml` | Deleted: Flagger owns the route |

> [!IMPORTANT]
> Two commits: Flagger first, then podinfo's side. The Canary and
> MetricTemplate kinds come from Flagger's chart.

### 5.1 Flagger

**Change:** the chart, pointed at Gateway API and refresher 7's Prometheus.

```bash
mkdir -p infrastructure/base/flagger
```

**Write `infrastructure/base/flagger/namespace.yaml`**
```yaml
# infrastructure/base/flagger/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: flagger-system
```

**Write `infrastructure/base/flagger/source.yaml`**
```yaml
# infrastructure/base/flagger/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: flagger
  namespace: flagger-system
spec:
  interval: 1h
  url: https://flagger.app
```

**Write `infrastructure/base/flagger/release.yaml`**
```yaml
# infrastructure/base/flagger/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: flagger
  namespace: flagger-system
spec:
  interval: 10m
  chart:
    spec:
      chart: flagger
      version: 1.45.0
      sourceRef:
        kind: HelmRepository
        name: flagger
  valuesFrom:
    - kind: ConfigMap
      name: flagger-values-base
```

**Write `infrastructure/base/flagger/values.yaml`**
```yaml
# infrastructure/base/flagger/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: flagger-values-base
  namespace: flagger-system
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    meshProvider: gatewayapi:v1
    prometheus:
      install: false
    metricsServer: http://kube-prometheus-stack-prometheus.monitoring:9090
```

| Value | Why |
| --- | --- |
| `meshProvider: gatewayapi:v1` | Flagger shifts traffic by writing HTTPRoute weights |
| `prometheus.install: false` | Refresher 7's Prometheus is used instead of the chart's own |
| `metricsServer` | Where Flagger runs metric queries |

Its namespace goes in the Alert:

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
    - { kind: ImageRepository, name: "*", namespace: podinfo }
    - { kind: ImagePolicy, name: "*", namespace: podinfo }
    - { kind: ImageUpdateAutomation, name: "*", namespace: podinfo }
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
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
    - { kind: ImageRepository, name: "*", namespace: podinfo }
    - { kind: ImagePolicy, name: "*", namespace: podinfo }
    - { kind: ImageUpdateAutomation, name: "*", namespace: podinfo }
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
    # ── new ──
    - { kind: HelmRelease, name: "*", namespace: flagger-system }
    - { kind: HelmRepository, name: "*", namespace: flagger-system }
    # ── end new ──
```

Commit it and wait for Ready:

```bash
git pull
git add infrastructure/
git commit -m "Flagger with Flux"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get helmreleases -n flagger-system -w
```

### 5.2 The loadtester

**Problem:** the analysis needs traffic to measure, and the canary gets
none until weight shifts to it.

**Change:** a HelmRelease in `podinfo` for the `loadtester` chart. It needs
no HelmRepository of its own: `sourceRef` names 5.1's `flagger` one in
`flagger-system`, which serves this chart too.

**Write `apps/base/podinfo/loadtester.yaml`**
```yaml
# apps/base/podinfo/loadtester.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: loadtester
  namespace: podinfo
spec:
  interval: 10m
  chart:
    spec:
      chart: loadtester
      version: 0.39.0
      sourceRef:
        kind: HelmRepository
        name: flagger
        namespace: flagger-system
```

### 5.3 The Canary

**Change:** a Canary for Deployment `podinfo`. Flagger writes podinfo's
HTTPRoute from `spec.service.gatewayRefs`, so refresher 4's
`sectionName: https` pin moves here.

**Write `apps/base/podinfo/canary.yaml`**
```yaml
# apps/base/podinfo/canary.yaml
apiVersion: flagger.app/v1beta1
kind: Canary
metadata:
  name: podinfo
  namespace: podinfo
spec:
  targetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: podinfo
  service:
    port: 9898
    hosts: ["podinfo.${CLUSTER_DOMAIN}"]
    gatewayRefs:
      - name: web
        namespace: gateway
        sectionName: https
  analysis:
    interval: 30s
    threshold: 3
    stepWeight: 10
    maxWeight: 50
    webhooks:
      - name: load
        url: http://loadtester.podinfo/
        metadata:
          cmd: "hey -z 1m -q 10 -c 2 -host podinfo.${CLUSTER_DOMAIN} https://cilium-gateway-web.gateway/"
```

| Field | Why |
| --- | --- |
| `spec.analysis.interval` | One step every 30s |
| `spec.analysis.threshold` | Three failed checks roll back |
| `spec.analysis.stepWeight`, `maxWeight` | 10% more traffic per step, promote at 50% |
| `webhooks[load].metadata.cmd` | Load through the Gateway, not straight to the canary Service: Hubble only records HTTP metrics for traffic Cilium's Envoy handles, and the weighted split only happens there. Over HTTPS, since plain HTTP only gets the redirect; `hey` sends the `-host` name as SNI and skips certificate checks. |

### 5.4 podinfo's own Service off

**Problem:** Flagger creates Services `podinfo`, `podinfo-primary` and
`podinfo-canary`; the chart's Service would clash.

**Change:** `service.enabled: false` in the base values.

**Replace `apps/base/podinfo/values.yaml`**

Before:
```yaml
# apps/base/podinfo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: podinfo-values-base
  namespace: podinfo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    replicaCount: 2
```

After:
```yaml
# apps/base/podinfo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: podinfo-values-base
  namespace: podinfo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    replicaCount: 2
    # ── new ──
    service:
      enabled: false
    # ── end new ──
```

### 5.5 Drift detection ignores replicas

**Problem:** Flagger scales Deployment `podinfo` to zero between releases,
and helm-controller's drift detection would scale it back.

**Change:** `spec.driftDetection.ignore` for `/spec/replicas` on
Deployments.

**Replace `apps/base/podinfo/release.yaml`**

Before:
```yaml
# apps/base/podinfo/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: podinfo
  namespace: podinfo
spec:
  interval: 10m
  driftDetection:
    mode: enabled
  chartRef:
    kind: OCIRepository
    name: podinfo
  valuesFrom:
    - kind: ConfigMap
      name: podinfo-values-base
    - kind: ConfigMap
      name: podinfo-values-${CLUSTER_NAME}
  values:
    image:
      tag: 6.7.1 # {"$imagepolicy": "podinfo:podinfo:tag"}
```

After:
```yaml
# apps/base/podinfo/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: podinfo
  namespace: podinfo
spec:
  interval: 10m
  driftDetection:
    mode: enabled
    # ── new ──
    ignore:
      - paths: ["/spec/replicas"]
        target:
          kind: Deployment
    # ── end new ──
  chartRef:
    kind: OCIRepository
    name: podinfo
  valuesFrom:
    - kind: ConfigMap
      name: podinfo-values-base
    - kind: ConfigMap
      name: podinfo-values-${CLUSTER_NAME}
  values:
    image:
      tag: 6.7.1 # {"$imagepolicy": "podinfo:podinfo:tag"}
```

### 5.6 Hand the route to Flagger

**Change:** delete podinfo's HTTPRoute; Flagger writes its own.

```bash
git rm apps/base/podinfo/route.yaml
```

Then commit podinfo's side:

```bash
git pull
git add apps/
git commit -m "Canary releases for podinfo"
git push
flux --context k3d-dev reconcile kustomization apps-base --with-source
flux --context k3d-dev reconcile kustomization apps-dev --with-source
kubectl --context k3d-dev get canaries -n podinfo -w
```

## 6. Verify

Once the Canary is `Initialized`:

```bash
kubectl --context k3d-dev get deploy,httproutes -n podinfo
curl -s https://podinfo.kube.internal/ | jq .message
```

Expected: Deployment `podinfo` at 0, `podinfo-primary` serving, an HTTPRoute
`podinfo` written by Flagger, and `"k3d"`.

sofka / k9s: `:canaries podinfo`, `:deploy podinfo`, `:httproutes podinfo`

## 7. Experiment

Flagger starts a canary whenever the Deployment's pod template changes, so
each release below changes a value in Git. In a second terminal, keep this
running to see which version answers:

```bash
while true; do curl -s https://podinfo.kube.internal/ | jq -r .message; sleep 1; done
```

| Change | File | Result |
| --- | --- | --- |
| `stepWeight: 25`, with a new message to make a release | `apps/base/podinfo/canary.yaml`, `apps/dev/podinfo/values.yaml` | Two steps, 25 and 50, then promotion. Put 10 back before 7.2 |

### 7.1 A release

**Change:** a new message.

**Replace `apps/dev/podinfo/values.yaml`**

Before:
```yaml
# apps/dev/podinfo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: podinfo-values-dev
  namespace: podinfo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    ui:
      message: k3d
    image:
      repository: k3d-registry.localhost:5000/podinfo
```

After:
```yaml
# apps/dev/podinfo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: podinfo-values-dev
  namespace: podinfo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    # ── new ──
    ui:
      message: release one
    # ── end new ──
    image:
      repository: k3d-registry.localhost:5000/podinfo
```

```bash
git pull
git add apps/dev/podinfo/values.yaml
git commit -m "podinfo: release one"
git push
flux --context k3d-dev reconcile kustomization apps-dev --with-source
kubectl --context k3d-dev get canaries -n podinfo -w
```

Expected: the weights move 10% at a time, and the loop answers with both
messages until it promotes. Watch the weights with
`kubectl --context k3d-dev -n podinfo get httproute podinfo -o yaml`
(sofka / k9s: `d` on the route).

### 7.2 A faulty release, with nothing watching

**Change:** a new message, and `faults.error: true` in the podinfo chart's
values, which makes podinfo answer about a third of requests with an error.

> [!NOTE]
> `faults` is a podinfo feature, not Flagger's or Kubernetes'. podinfo is
> a demo app with fault injection built in: the chart turns `faults.error`
> into podinfo's own `--random-error` flag. Your own apps have nothing like
> it: their faulty release is simply a bad build. Flagger never sees the
> flag, only the errors it causes.

| Field | Why |
|---|---|
| `ui.message` | A visible change, so the loop shows which release answered |
| `faults.error` | podinfo chart value; adds `--random-error=true` to podinfo's container args: about 1 in 3 responses become errors |

**Replace `apps/dev/podinfo/values.yaml`**

Before:
```yaml
# apps/dev/podinfo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: podinfo-values-dev
  namespace: podinfo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    ui:
      message: release one
    image:
      repository: k3d-registry.localhost:5000/podinfo
```

After:
```yaml
# apps/dev/podinfo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: podinfo-values-dev
  namespace: podinfo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    ui:
      # ── new ──
      message: release two
    faults: # podinfo's built-in fault injection, not a Flagger setting
      error: true
    # ── end new ──
    image:
      repository: k3d-registry.localhost:5000/podinfo
```

```bash
git pull
git add apps/dev/podinfo/values.yaml
git commit -m "podinfo: faulty release"
git push
flux --context k3d-dev reconcile kustomization apps-dev --with-source
kubectl --context k3d-dev get canaries -n podinfo -w
```

Expected: the Canary's `analysis` has no `metrics` yet, so no check fails:
Flagger promotes, and the loop prints nothing but errors. Revert the commit,
the way you would in real life:

```bash
git pull
git revert --no-edit -m 1 HEAD   # HEAD is the PR's merge commit
git push
flux --context k3d-dev reconcile kustomization apps-dev --with-source
kubectl --context k3d-dev get canaries -n podinfo -w
```

Wait for `Succeeded`: `apps/dev/podinfo/values.yaml` is back to `release
one`.

### 7.3 A metric check, and the faulty release again

**Problem:** Flagger's built-in metrics for `gatewayapi` read Envoy's own
metrics, which Cilium doesn't export.

**Change:** a MetricTemplate on Hubble's HTTP metrics, counting the
canary's share of 5xx responses. Canary pods run as Deployment `podinfo`,
primary as `podinfo-primary`. `destination_workload` and
`destination_namespace` exist only with refresher 7's `labelsContext`. Run the
query in Prometheus first.

**Write `apps/base/podinfo/metric-template.yaml`**
```yaml
# apps/base/podinfo/metric-template.yaml
apiVersion: flagger.app/v1beta1
kind: MetricTemplate
metadata:
  name: error-rate
  namespace: podinfo
spec:
  provider:
    type: prometheus
    address: http://kube-prometheus-stack-prometheus.monitoring:9090
  query: |
    100 * (sum(rate(hubble_http_requests_total{destination_namespace="podinfo",destination_workload="podinfo",status=~"5.."}[1m])) or vector(0))
      /
    sum(rate(hubble_http_requests_total{destination_namespace="podinfo",destination_workload="podinfo"}[1m]))
```

`or vector(0)` makes no errors count as 0. Without it the query returns
nothing until the first 5xx, and Flagger fails a check that returns nothing.
With no traffic at all it still returns nothing, so the check still fails.

**Change:** the Canary checks it, failing above 1%.

**Replace `apps/base/podinfo/canary.yaml`**

Before:
```yaml
# apps/base/podinfo/canary.yaml
apiVersion: flagger.app/v1beta1
kind: Canary
metadata:
  name: podinfo
  namespace: podinfo
spec:
  targetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: podinfo
  service:
    port: 9898
    hosts: ["podinfo.${CLUSTER_DOMAIN}"]
    gatewayRefs:
      - name: web
        namespace: gateway
        sectionName: https
  analysis:
    interval: 30s
    threshold: 3
    stepWeight: 10
    maxWeight: 50
    webhooks:
      - name: load
        url: http://loadtester.podinfo/
        metadata:
          cmd: "hey -z 1m -q 10 -c 2 -host podinfo.${CLUSTER_DOMAIN} https://cilium-gateway-web.gateway/"
```

After:
```yaml
# apps/base/podinfo/canary.yaml
apiVersion: flagger.app/v1beta1
kind: Canary
metadata:
  name: podinfo
  namespace: podinfo
spec:
  targetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: podinfo
  service:
    port: 9898
    hosts: ["podinfo.${CLUSTER_DOMAIN}"]
    gatewayRefs:
      - name: web
        namespace: gateway
        sectionName: https
  analysis:
    interval: 30s
    threshold: 3
    stepWeight: 10
    maxWeight: 50
    # ── new ──
    metrics:
      - name: error-rate
        templateRef:
          name: error-rate
        thresholdRange:
          max: 1
        interval: 1m
    # ── end new ──
    webhooks:
      - name: load
        url: http://loadtester.podinfo/
        metadata:
          cmd: "hey -z 1m -q 10 -c 2 -host podinfo.${CLUSTER_DOMAIN} https://cilium-gateway-web.gateway/"
```

```bash
git pull
git add apps/
git commit -m "podinfo: error-rate check"
git push
flux --context k3d-dev reconcile kustomization apps-base --with-source
flux --context k3d-dev reconcile kustomization apps-dev --with-source
```

**Change:** the same faulty release as 7.2: podinfo's built-in
`faults.error`.

**Replace `apps/dev/podinfo/values.yaml`**

Before:
```yaml
# apps/dev/podinfo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: podinfo-values-dev
  namespace: podinfo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    ui:
      message: release one
    image:
      repository: k3d-registry.localhost:5000/podinfo
```

After:
```yaml
# apps/dev/podinfo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: podinfo-values-dev
  namespace: podinfo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    ui:
      # ── new ──
      message: release two
    faults: # podinfo's built-in fault injection, not a Flagger setting
      error: true
    # ── end new ──
    image:
      repository: k3d-registry.localhost:5000/podinfo
```

```bash
git pull
git add apps/dev/podinfo/values.yaml
git commit -m "podinfo: faulty release again"
git push
flux --context k3d-dev reconcile kustomization apps-dev --with-source
kubectl --context k3d-dev get canaries -n podinfo -w
```

Expected: it rolls back after `threshold` failed checks, and the primary
keeps serving. But Git still says broken: a rollback reverts the cluster,
not Git. Ask why it failed, then revert:

```bash
kubectl --context k3d-dev -n podinfo events --for canary/podinfo
kubectl --context k3d-dev -n flagger-system logs deploy/flagger --tail 50
git pull
git revert --no-edit -m 1 HEAD   # HEAD is the PR's merge commit
git push
flux --context k3d-dev reconcile kustomization apps-dev --with-source
```

sofka / k9s: `d` on the Canary; `:pods flagger-system`, `l`.

> [!TIP]
> A sofka extra ([refresher 0](00-tools.md)): open `:canaries podinfo` before
> the faulty release. `T` on the Canary records each condition change with a
> timestamp, `E` gives Flagger's events for each failed check, and `T` on
> Deployment `podinfo` shows the canary scaling up and back to zero.

## 8. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Deployment `podinfo` sits at 0 replicas | Expected: traffic goes to `podinfo-primary`; the original runs only during a canary | Look at `podinfo-primary` |
| A faulty release is promoted | The Canary has no `metrics`, or the query returns nothing | 7.3's MetricTemplate; run its query in Prometheus |
| Analysis fails with no data | No traffic to measure | The loadtester webhook; check `loadtester` is Ready |
| No `destination_workload` label on Hubble metrics | `labelsContext` is missing from Cilium's values | [Refresher 7](07-monitoring.md) step 5.5 |
| Helm and Flagger fight over replicas | Drift detection without the `/spec/replicas` ignore | 5.5 |
| The rollback worked, but Git still holds the bad version | A rollback reverts the cluster, not Git | `git revert` the commit |

## 9. Exercises

1. Mirror a new tag (refresher 9 commits it) and watch the whole chain: commit,
   HelmRelease upgrade, canary analysis, promotion.
2. Add a latency check from `hubble_http_request_duration_seconds`.
3. Harder: replace the weighted rollout with header-based A/B testing
   (`analysis.match` on a header, `iterations` instead of `maxWeight`), and
   route only `x-canary: true` traffic to the new version.
   The load test needs the header too (`-H 'x-canary: true'` in the `hey`
   command), or the canary gets no traffic to measure.

## 10. Retire podinfo

podinfo was the example workload for refreshers 2 to 10; nothing after this
needs it. Flagger stays, and so do the app layers, for the next apps.

**Change:** delete podinfo's folders, keep each layer's folder with a
`.gitkeep` (Git can't hold an empty folder), take podinfo's lines out of
the Alert, and remove Flux's commit-signing key
([refresher 9](09-image-promotion.md), 5.4): its Secret, and its public half
from `git-signers`. One commit.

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
    - { kind: ImageRepository, name: "*", namespace: podinfo }
    - { kind: ImagePolicy, name: "*", namespace: podinfo }
    - { kind: ImageUpdateAutomation, name: "*", namespace: podinfo }
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
    - { kind: HelmRelease, name: "*", namespace: flagger-system }
    - { kind: HelmRepository, name: "*", namespace: flagger-system }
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
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
    - { kind: HelmRelease, name: "*", namespace: flagger-system }
    - { kind: HelmRepository, name: "*", namespace: flagger-system }
```

`git-signers` is rebuilt with refresher 6's command, without `fluxcdbot`:

```bash
git pull
git rm -r apps/base/podinfo apps/dev/podinfo
git rm secrets/dev/podinfo-flux-commit-signing.yaml
touch apps/base/.gitkeep apps/dev/.gitkeep
kubectl --context k3d-dev -n flux-system create secret generic git-signers \
  --from-literal=github.asc="$(curl -fsSL https://github.com/web-flow.gpg)" \
  --from-literal=bourbonfgiles.sshpub="$(cut -d' ' -f1,2 ~/.ssh/id_ed25519.pub)" \
  --dry-run=client -o yaml > infrastructure/dev-config/flux/git-signers.yaml
git add apps/ infrastructure/dev-config/flux/
git commit -m "Retire podinfo"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
flux --context k3d-dev reconcile kustomization apps-dev
flux --context k3d-dev reconcile kustomization apps-base
kubectl --context k3d-dev get namespace podinfo
```

Expected: `NotFound` once it's done. `prune` deletes everything podinfo had:
the namespace, the HelmReleases, the image automation, its signing Secret and
the Canary.

## 11. Summary

- A Canary makes Flagger own Deployment `podinfo`'s rollouts: `-primary`
  serves, the original becomes the canary during a release.
- Each step shifts HTTPRoute weight, runs the loadtester, and checks a
  MetricTemplate on Hubble's HTTP metrics.
- A failed analysis rolls the cluster back; Git still needs a revert.
- podinfo is retired; Flagger and the app layers stay.
- [Refresher 11](11-otel-demo.md) deploys a 20-service shop.

**Further reading**

- [Flagger: Gateway API progressive delivery](https://docs.flagger.app/tutorials/gatewayapi-progressive-delivery)
- [Flagger deployment strategies](https://docs.flagger.app/usage/deployment-strategies)
- [Flagger metrics analysis](https://docs.flagger.app/usage/metrics)
- [Cilium metrics](https://docs.cilium.io/en/stable/observability/metrics/)
