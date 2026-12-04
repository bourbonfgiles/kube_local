# 16. Chaos Mesh with an on/off switch

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

Scheduled experiments that kill pods, add latency and burn CPU in the shop,
all switched on and off by one value in Git.

**Why:** breaking things on purpose, on a schedule, finds out what copes
before a real failure does. One switch in Git makes it safe to leave
installed.

```mermaid
flowchart LR
  sched["Schedule pod-kill<br/>@every 5m"] --> ctrl["chaos-controller-manager"]
  ctrl -->|"creates"| exp["PodChaos"]
  exp --> daemon["chaos-daemon<br/>on the target's node"]
  daemon -->|"kill / tc / stress<br/>via containerd"| pod["Target pod"]
  dash["chaos-dashboard :2333"] --> ctrl
```

## 1. Concepts

Netflix's Chaos Monkey started chaos engineering by killing instances at
random. **Chaos Mesh** does the same inside Kubernetes, with a kind per kind
of failure:

| Kind | Breaks |
| --- | --- |
| `PodChaos` | Kills pods or containers, or makes them fail |
| `NetworkChaos` | Adds latency, loss, duplication or a partition between pods |
| `StressChaos` | Burns CPU or memory inside a container |
| `IOChaos`, `TimeChaos`, `DNSChaos`... | Slow disks, skewed clocks, wrong DNS answers |
| `Schedule` | Runs any of the above on a cron schedule |

| Component | Does |
| --- | --- |
| chaos-controller-manager | Decides what to break; creates an experiment from each Schedule run |
| chaos-daemon | A privileged DaemonSet that does the breaking, reaching containers through the container runtime |
| chaos-dashboard | A UI on port 2333 |

A Schedule is paused when it carries the annotation
`experiment.chaos-mesh.org/pause: "true"`; any other value runs it. That's
the switch this lesson builds, with kustomize-controller's
`postBuild.substitute` setting the value.

## 2. On EKS

AWS Fault Injection Service for AWS-level faults (terminate instances,
throttle APIs), or Chaos Mesh/Litmus on EKS for pod-level ones. On EKS the
runtime is containerd at its default socket, so the k3s socket setting below
goes away.

## 3. Prerequisites

**In the cluster:** Flux ([lesson 2](02-flux.md)) and something worth
breaking: the OpenTelemetry Demo ([lesson 11](11-otel-demo.md)) shows
failures clearly in Jaeger and Grafana.

```bash
kubectl --context k3d-dev get pods -n otel-demo
```

**On your machine:** `kubectl`, `helm`, `flux`, `git`, and `sofka` or `k9s`
([lesson 0](00-tools.md)).

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Below, experiments live in Git behind one switch.

By hand, Chaos Mesh is one `helm` command, and an experiment runs the moment
it's applied:

**Example only: don't run it**
```bash
helm --kube-context k3d-dev upgrade --install chaos-mesh chaos-mesh --repo https://charts.chaos-mesh.org \
  --version 2.8.5 -n chaos-mesh --create-namespace -f values-dev.yaml
kubectl --context k3d-dev apply -f pod-kill.yaml
```

Nothing records who broke what, or how to stop it all at once.

## 5. Configure

| Kind | Name | File |
| --- | --- | --- |
| Namespace | `chaos-mesh` | `infrastructure/base/chaos-mesh/namespace.yaml` |
| HelmRepository | `chaos-mesh` | `infrastructure/base/chaos-mesh/source.yaml` |
| HelmRelease | `chaos-mesh` | `infrastructure/base/chaos-mesh/release.yaml` |
| ConfigMap | `chaos-mesh-values-dev` | `infrastructure/dev/chaos-mesh/values.yaml` |
| HTTPRoute | `chaos-mesh/dashboard` | `infrastructure/base/chaos-mesh/route.yaml` |
| Alert, changed | `flux-system/discord` | `infrastructure/dev-config/flux/notifications.yaml`: adds `chaos-mesh` |
| Kustomization | `flux-system/chaos` | `clusters/dev/chaos.yaml` |
| Namespace, Schedules | `chaos` | `chaos/*.yaml` |

### 5.1 The chart

**Problem:** the chart's default runtime is Docker; k3s runs containerd at
its own socket.

**Change:** the chart, with dev values for k3s's containerd. The
HelmRelease reads only the dev ConfigMap,
`chaos-mesh-values-${CLUSTER_NAME}`: nothing here is shared.

```bash
mkdir -p infrastructure/base/chaos-mesh infrastructure/dev/chaos-mesh chaos
```

**Write `infrastructure/base/chaos-mesh/namespace.yaml`**
```yaml
# infrastructure/base/chaos-mesh/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: chaos-mesh
```

**Write `infrastructure/base/chaos-mesh/source.yaml`**
```yaml
# infrastructure/base/chaos-mesh/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: chaos-mesh
  namespace: chaos-mesh
spec:
  interval: 1h
  url: https://charts.chaos-mesh.org
```

**Write `infrastructure/base/chaos-mesh/release.yaml`**
```yaml
# infrastructure/base/chaos-mesh/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: chaos-mesh
  namespace: chaos-mesh
spec:
  interval: 10m
  chart:
    spec:
      chart: chaos-mesh
      version: 2.8.5
      sourceRef:
        kind: HelmRepository
        name: chaos-mesh
  valuesFrom:
    - kind: ConfigMap
      name: chaos-mesh-values-${CLUSTER_NAME}
```

**Write `infrastructure/dev/chaos-mesh/values.yaml`**
```yaml
# infrastructure/dev/chaos-mesh/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: chaos-mesh-values-dev
  namespace: chaos-mesh
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    chaosDaemon:
      runtime: containerd
      socketPath: /run/k3s/containerd/containerd.sock   # k3s's, not the default
    dashboard:
      securityMode: false   # no login; local only
```

### 5.2 The dashboard route

**Change:** an HTTPRoute to Service `chaos-dashboard` on port 2333.

**Write `infrastructure/base/chaos-mesh/route.yaml`**
```yaml
# infrastructure/base/chaos-mesh/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: dashboard
  namespace: chaos-mesh
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: https
  hostnames: ["chaos.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: chaos-dashboard
          port: 2333
```

### 5.3 Failures in `chaos-mesh` to Discord

**Change:** two lines in the Alert. Namespace `chaos` holds only Chaos Mesh
objects, and its Kustomization is in `flux-system`, so it needs none.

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
    - { kind: GitRepository, name: "*", namespace: kube-system }
    - { kind: HelmRelease, name: "*", namespace: cert-manager }
    - { kind: OCIRepository, name: "*", namespace: cert-manager }
    - { kind: HelmRelease, name: "*", namespace: external-dns }
    - { kind: HelmRepository, name: "*", namespace: external-dns }
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
    - { kind: HelmRelease, name: "*", namespace: flagger-system }
    - { kind: HelmRepository, name: "*", namespace: flagger-system }
    - { kind: HelmRelease, name: "*", namespace: otel-demo }
    - { kind: HelmRepository, name: "*", namespace: otel-demo }
    - { kind: HelmRelease, name: "*", namespace: keda }
    - { kind: HelmRepository, name: "*", namespace: keda }
    - { kind: HelmRelease, name: "*", namespace: minecraft }
    - { kind: HelmRepository, name: "*", namespace: minecraft }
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
    - { kind: GitRepository, name: "*", namespace: kube-system }
    - { kind: HelmRelease, name: "*", namespace: cert-manager }
    - { kind: OCIRepository, name: "*", namespace: cert-manager }
    - { kind: HelmRelease, name: "*", namespace: external-dns }
    - { kind: HelmRepository, name: "*", namespace: external-dns }
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
    - { kind: HelmRelease, name: "*", namespace: flagger-system }
    - { kind: HelmRepository, name: "*", namespace: flagger-system }
    - { kind: HelmRelease, name: "*", namespace: otel-demo }
    - { kind: HelmRepository, name: "*", namespace: otel-demo }
    - { kind: HelmRelease, name: "*", namespace: keda }
    - { kind: HelmRepository, name: "*", namespace: keda }
    - { kind: HelmRelease, name: "*", namespace: minecraft }
    - { kind: HelmRepository, name: "*", namespace: minecraft }
    # ── new ──
    - { kind: HelmRelease, name: "*", namespace: chaos-mesh }
    - { kind: HelmRepository, name: "*", namespace: chaos-mesh }
    # ── end new ──
```

### 5.4 The switch

**Problem:** experiments need one value that reaches all of them, and they
can only apply once Chaos Mesh's CRDs exist.

**Change:** a Kustomization `chaos` for folder `./chaos`, depending on
`infra-dev`, with `postBuild.substitute` setting `CHAOS_PAUSED`.

**Write `clusters/dev/chaos.yaml`**
```yaml
# clusters/dev/chaos.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: chaos
  namespace: flux-system
spec:
  dependsOn:
    - name: infra-dev
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./chaos
  prune: true
  postBuild:
    substitute:
      CHAOS_PAUSED: "true"
```

| Field | Why |
| --- | --- |
| `spec.dependsOn` | Waits for `infra-dev`, which installs Chaos Mesh and its CRDs |
| `spec.postBuild.substitute.CHAOS_PAUSED` | Replaces `${CHAOS_PAUSED}` in every file under `./chaos` before applying |

### 5.5 Experiments on a schedule

**Change:** a namespace and two Schedules, each with the pause annotation.
`${CHAOS_PAUSED:=true}` means "true if unset".

**Write `chaos/namespace.yaml`**
```yaml
# chaos/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: chaos
```

**Write `chaos/pod-kill.yaml`**
```yaml
# chaos/pod-kill.yaml
apiVersion: chaos-mesh.org/v1alpha1
kind: Schedule
metadata:
  name: pod-kill
  namespace: chaos
  annotations:
    experiment.chaos-mesh.org/pause: "${CHAOS_PAUSED:=true}"
spec:
  schedule: "@every 5m"
  type: PodChaos
  historyLimit: 5
  concurrencyPolicy: Forbid
  podChaos:
    action: pod-kill
    mode: one
    selector:
      namespaces: [otel-demo]
```

**Write `chaos/latency.yaml`**
```yaml
# chaos/latency.yaml
apiVersion: chaos-mesh.org/v1alpha1
kind: Schedule
metadata:
  name: cart-latency
  namespace: chaos
  annotations:
    experiment.chaos-mesh.org/pause: "${CHAOS_PAUSED:=true}"
spec:
  schedule: "@every 15m"
  type: NetworkChaos
  historyLimit: 5
  concurrencyPolicy: Forbid
  networkChaos:
    action: delay
    mode: all
    selector:
      namespaces: [otel-demo]
      labelSelectors:
        app.kubernetes.io/component: cart
    delay:
      latency: 200ms
    duration: 2m
```

| Field | Why |
| --- | --- |
| `metadata.annotations` pause value | Quoted: annotation values are strings, and an unquoted `true` is rejected |
| `spec.concurrencyPolicy: Forbid` | No new run while the last is still going |
| `spec.historyLimit` | Keeps the last five experiments for inspection |
| `podChaos.selector.namespaces` | Scope: only the shop |

> [!WARNING]
> Don't `kubectl apply` files from `chaos/` by hand. Without
> kustomize-controller's substitution, the annotation is the literal string
> `${CHAOS_PAUSED:=true}`, which isn't `"true"`, so the Schedule runs. To
> check one is valid, use
> `kubectl --context k3d-dev apply --dry-run=server -f chaos/pod-kill.yaml`.

## 6. Deploy

```bash
git pull
git add clusters/ infrastructure/ chaos/
git commit -m "Chaos Mesh and paused experiments"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
```

## 7. Verify

```bash
kubectl --context k3d-dev get helmreleases -n chaos-mesh
kubectl --context k3d-dev get schedules -n chaos
kubectl --context k3d-dev get schedule pod-kill -n chaos -o jsonpath='{.metadata.annotations}'
```

Expected: the HelmRelease Ready, both Schedules listed, and
`experiment.chaos-mesh.org/pause` `"true"`: they're there, paused. The
dashboard is at <https://chaos.kube.internal>.

sofka / k9s: `:schedules chaos`.

## 8. Experiment

Every change is a commit; 8.2 pauses everything again. What broke, in
order:

```bash
kubectl --context k3d-dev get events -n otel-demo --sort-by=.lastTimestamp
```

sofka `T` on a Deployment; k9s `:events otel-demo`.

> [!TIP]
> A sofka extra ([lesson 0](00-tools.md)), and where its timeline earns its
> keep. Open `:workloads otel-demo` before flipping the switch: `ctrl-z`
> keeps only what's hurt right now, `T` on a Deployment says when it lost
> pods and when it had them back, and `:bundle` on it writes the incident
> up.

### 8.1 Flip the switch

**Change:** `CHAOS_PAUSED: "false"`.

**Replace `clusters/dev/chaos.yaml`**

Before:
```yaml
# clusters/dev/chaos.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: chaos
  namespace: flux-system
spec:
  dependsOn:
    - name: infra-dev
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./chaos
  prune: true
  postBuild:
    substitute:
      CHAOS_PAUSED: "true"
```

After:
```yaml
# clusters/dev/chaos.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: chaos
  namespace: flux-system
spec:
  dependsOn:
    - name: infra-dev
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./chaos
  prune: true
  postBuild:
    substitute:
      # ── new ──
      CHAOS_PAUSED: "false"
      # ── end new ──
```

**Change:** pod-kill every minute rather than five, while you watch.

**Replace `chaos/pod-kill.yaml`**

Before:
```yaml
# chaos/pod-kill.yaml
apiVersion: chaos-mesh.org/v1alpha1
kind: Schedule
metadata:
  name: pod-kill
  namespace: chaos
  annotations:
    experiment.chaos-mesh.org/pause: "${CHAOS_PAUSED:=true}"
spec:
  schedule: "@every 5m"
  type: PodChaos
  historyLimit: 5
  concurrencyPolicy: Forbid
  podChaos:
    action: pod-kill
    mode: one
    selector:
      namespaces: [otel-demo]
```

After:
```yaml
# chaos/pod-kill.yaml
apiVersion: chaos-mesh.org/v1alpha1
kind: Schedule
metadata:
  name: pod-kill
  namespace: chaos
  annotations:
    experiment.chaos-mesh.org/pause: "${CHAOS_PAUSED:=true}"
spec:
  # ── new ──
  schedule: "@every 1m"
  # ── end new ──
  type: PodChaos
  historyLimit: 5
  concurrencyPolicy: Forbid
  podChaos:
    action: pod-kill
    mode: one
    selector:
      namespaces: [otel-demo]
```

```bash
git pull
git add clusters/dev/chaos.yaml chaos/pod-kill.yaml
git commit -m "Chaos on, pod-kill every minute"
git push
flux --context k3d-dev reconcile kustomization chaos --with-source
kubectl --context k3d-dev get pods -n otel-demo -w
```

Expected: a random demo pod dies each minute, and each run leaves a
PodChaos in `chaos`: `kubectl --context k3d-dev get podchaos -n chaos`.
Which ones does the shop notice?

With the switch on, each row below is one commit, then its revert. Try any
you like.

| Change | File | Result |
| --- | --- | --- |
| `action: pod-kill`, `mode: fixed-percent`, `value: "50"` | `chaos/pod-kill.yaml` | Half the namespace dies each run |
| `action: container-kill`, `mode: one`, `containerNames: [cart]`, selector `app.kubernetes.io/component: cart` | `chaos/pod-kill.yaml` | `RESTARTS` goes up; the pod survives |
| A one-off NetworkChaos, `delay.latency: 200ms`, `duration: 2m`, on cart, with the same pause annotation | `chaos/latency-now.yaml` | Slow cart spans in Jaeger for two minutes. It runs once, so `git rm` it afterwards |

### 8.2 Pause everything

**Change:** pod-kill back to every 5 minutes, and `CHAOS_PAUSED: "true"`.

**Replace `chaos/pod-kill.yaml`**

Before:
```yaml
# chaos/pod-kill.yaml
apiVersion: chaos-mesh.org/v1alpha1
kind: Schedule
metadata:
  name: pod-kill
  namespace: chaos
  annotations:
    experiment.chaos-mesh.org/pause: "${CHAOS_PAUSED:=true}"
spec:
  schedule: "@every 1m"
  type: PodChaos
  historyLimit: 5
  concurrencyPolicy: Forbid
  podChaos:
    action: pod-kill
    mode: one
    selector:
      namespaces: [otel-demo]
```

After:
```yaml
# chaos/pod-kill.yaml
apiVersion: chaos-mesh.org/v1alpha1
kind: Schedule
metadata:
  name: pod-kill
  namespace: chaos
  annotations:
    experiment.chaos-mesh.org/pause: "${CHAOS_PAUSED:=true}"
spec:
  # ── new ──
  schedule: "@every 5m"
  # ── end new ──
  type: PodChaos
  historyLimit: 5
  concurrencyPolicy: Forbid
  podChaos:
    action: pod-kill
    mode: one
    selector:
      namespaces: [otel-demo]
```

**Replace `clusters/dev/chaos.yaml`**

Before:
```yaml
# clusters/dev/chaos.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: chaos
  namespace: flux-system
spec:
  dependsOn:
    - name: infra-dev
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./chaos
  prune: true
  postBuild:
    substitute:
      CHAOS_PAUSED: "false"
```

After:
```yaml
# clusters/dev/chaos.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: chaos
  namespace: flux-system
spec:
  dependsOn:
    - name: infra-dev
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./chaos
  prune: true
  postBuild:
    substitute:
      # ── new ──
      CHAOS_PAUSED: "true"
      # ── end new ──
```

```bash
git pull
git add clusters/dev/chaos.yaml chaos/pod-kill.yaml
git commit -m "Chaos paused"
git push
flux --context k3d-dev reconcile kustomization chaos --with-source
kubectl --context k3d-dev get schedules -n chaos
```

Expected: no new experiments start; running ones finish their `duration`.

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Every experiment fails to inject | chaos-daemon can't find containers: the chart's default runtime is Docker | `chaosDaemon.runtime: containerd` and k3s's `socketPath` (5.1) |
| Kustomization `chaos` fails: annotation value is a boolean | The pause value is unquoted, so YAML makes `true` a boolean | Quote `"${CHAOS_PAUSED:=true}"` |
| A Schedule runs though the switch is off | It was applied by hand: the annotation is the literal `${CHAOS_PAUSED:=true}` | Let kustomize-controller apply it; `--dry-run=server` to check |
| Flipping the switch back has no effect at once | Running experiments finish their `duration` | Wait, or use the emergency stop (exercise 3) |
| Delays don't seem to land | NetworkChaos uses `tc` in the pod's network namespace; untested here beside Cilium's BPF programs | Check with Hubble |

> [!CAUTION]
> Scope selectors to namespaces you mean. One that matches `kube-system`
> takes the cluster down with it.

> [!NOTE]
> chaos-daemon runs privileged in the host's PID namespace. That's normal
> for Chaos Mesh, and a reason it stays off clusters you don't own.

## 10. Exercises

1. Flip `CHAOS_PAUSED` to `"false"` and push. Watch
   `kubectl --context k3d-dev get pods -n otel-demo -w`, the dashboard's
   timeline and Jaeger. Flip it back: no new experiments start; running
   ones finish their `duration`.
2. A StressChaos Schedule burning CPU in one service, and find it in
   Grafana.
3. Emergency stop without Git. Suspend first, or kustomize-controller puts
   the old value back:
   ```bash
   flux --context k3d-dev suspend kustomization chaos
   kubectl --context k3d-dev -n chaos annotate schedules --all \
     experiment.chaos-mesh.org/pause=true --overwrite
   ```
   Fix Git and push, then resume the Kustomization and lift the pause:
   ```bash
   flux --context k3d-dev resume kustomization chaos
   kubectl --context k3d-dev -n chaos annotate schedules --all \
     experiment.chaos-mesh.org/pause-
   ```
   From a TUI, sofka `t` suspends and resumes; k9s `Shift-t` (dotfiles
   plugin).
4. Harder: decide which demo services cope with losing a pod and which
   don't, then fix one with `replicas: 2` and a PodDisruptionBudget in its
   values, and prove it with the same experiment.

A lighter alternative is kube-monkey: opt-in by label, kills pods on a
schedule, and nothing else.

## 11. Summary

- Chaos Mesh breaks pods, networks and CPU through kinds such as PodChaos
  and NetworkChaos; a Schedule runs them on cron.
- One `postBuild.substitute` value on Kustomization `chaos` pauses or runs
  every Schedule through its annotation.
- Never apply `chaos/` by hand: unsubstituted, the switch is on.
- This is the last lesson; [the lesson index](README.md) lists them all.

**Further reading**

- [Chaos Mesh basic features](https://chaos-mesh.org/docs/basic-features/)
- [Chaos Mesh production install with Helm](https://chaos-mesh.org/docs/production-installation-using-helm/)
- [Chaos Mesh scheduling rules](https://chaos-mesh.org/docs/define-scheduling-rules/)
- [Flux post-build variable substitution](https://fluxcd.io/flux/components/kustomize/kustomizations/#post-build-variable-substitution)
