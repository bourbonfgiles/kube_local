# 13. Event-driven scaling with KEDA

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

The shop's `accounting` consumer scaling out when Kafka lag builds up and
back in when it clears, instead of on CPU.

**Scale a consumer on the work waiting for it, not on its CPU.**

**Why:** a queue worker's real signal is how much work is waiting. CPU says
little about it, and that signal lives outside Kubernetes.

![checkout produces to Kafka topic orders, accounting consumes, ScaledObject accounting reads the lag, KEDA feeds it to HPA keda-hpa-accounting, accounting scales from 1 to 3](images/13-keda.svg)

## 1. Concepts

The HorizontalPodAutoscaler scales on metrics the cluster already has,
usually CPU. **KEDA** reads event sources (Kafka lag, SQS depth, a
Prometheus query, a cron schedule) and feeds them to an HPA it manages.

| Piece | Does |
| --- | --- |
| `ScaledObject` | "Scale this Deployment on these triggers, between min and max replicas" |
| Scaler | One per trigger type. The `kafka` scaler reads a consumer group's lag. |
| keda-operator | Creates and owns the HPA, and scales between 0 and 1 itself |
| keda-operator-metrics-apiserver | Serves the trigger values to the HPA through the external metrics API |

The split matters: the HPA does 1 to N; only KEDA can go to and from 0,
because an HPA can't scale something with no pods to measure.

## 2. On EKS

KEDA on SQS queue depth or MSK consumer lag is the standard pattern for
queue workers, with the scaler authenticating through an IAM role (a
TriggerAuthentication with `podIdentity`).

## 3. Prerequisites

![Prerequisites: the OpenTelemetry Demo (refresher 11) and metrics-server from k3s; kubectl, helm, flux, sofka or k9s](images/13-prerequisites.svg)

From [refresher 11](11-otel-demo.md) and k3s; tools from [refresher 0](00-tools.md). Check them:

```bash
kubectl --context k3d-dev get deploy accounting kafka -n otel-demo
kubectl --context k3d-dev top nodes
```

Expected: both Deployments ready, and CPU and memory for every node.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Flux does the same from Git below.

**Example only: don't run it**
```bash
helm --kube-context k3d-dev upgrade --install keda keda --repo https://kedacore.github.io/charts \
  --version 2.21.0 -n keda --create-namespace
kubectl --context k3d-dev apply -f scaledobject.yaml
```

## 5. Configure and deploy

| Kind | Name | File | Change |
| --- | --- | --- | --- |
| Namespace | `keda` | `infrastructure/base/keda/namespace.yaml` | New |
| HelmRepository | `kedacore` | `infrastructure/base/keda/source.yaml` | New |
| HelmRelease | `keda` | `infrastructure/base/keda/release.yaml` | New |
| Alert | `flux-system/discord` | `infrastructure/dev-config/flux/notifications.yaml` | Adds `keda` |
| ScaledObject | `otel-demo/accounting` | `apps/base/otel-demo/scaledobject.yaml` | New |

No values ConfigMaps: KEDA's defaults are fine.

> [!IMPORTANT]
> Two commits. Kustomization `apps-base` can't apply a ScaledObject until
> KEDA's CRDs exist, and nothing else in `apps-base` applies meanwhile.

### 5.1 KEDA

**Change:** the chart, with its defaults.

```bash
mkdir -p infrastructure/base/keda
```

**Write `infrastructure/base/keda/namespace.yaml`**
```yaml
# infrastructure/base/keda/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: keda
```

**Write `infrastructure/base/keda/source.yaml`**
```yaml
# infrastructure/base/keda/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: kedacore
  namespace: keda
spec:
  interval: 1h
  url: https://kedacore.github.io/charts
```

**Write `infrastructure/base/keda/release.yaml`**
```yaml
# infrastructure/base/keda/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: keda
  namespace: keda
spec:
  interval: 10m
  chart:
    spec:
      chart: keda
      version: 2.21.0
      sourceRef:
        kind: HelmRepository
        name: kedacore
```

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
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
    - { kind: HelmRelease, name: "*", namespace: flagger-system }
    - { kind: HelmRepository, name: "*", namespace: flagger-system }
    - { kind: HelmRelease, name: "*", namespace: otel-demo }
    - { kind: HelmRepository, name: "*", namespace: otel-demo }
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
    - { kind: HelmRelease, name: "*", namespace: otel-demo }
    - { kind: HelmRepository, name: "*", namespace: otel-demo }
    # ── new ──
    - { kind: HelmRelease, name: "*", namespace: keda }
    - { kind: HelmRepository, name: "*", namespace: keda }
    # ── end new ──
```

Commit it and wait for Ready:

```bash
git pull
git add infrastructure/
git commit -m "KEDA with Flux"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get helmreleases -n keda -w
```

### 5.2 Look at the consumer and its topic

Nothing to change: the ScaledObject needs the topic, the consumer group and
the partition count. The Kafka tools live in `/opt/kafka/bin`, which isn't
on the image's PATH:

```bash
kubectl --context k3d-dev -n otel-demo exec deploy/kafka -- \
  /opt/kafka/bin/kafka-topics.sh --describe --topic orders --bootstrap-server localhost:9092
kubectl --context k3d-dev -n otel-demo exec deploy/kafka -- \
  /opt/kafka/bin/kafka-consumer-groups.sh --describe --group accounting --bootstrap-server localhost:9092
```

Expected: `PartitionCount: 3`, from `KAFKA_NUM_PARTITIONS` in
`apps/base/otel-demo/values.yaml` ([refresher 11](11-otel-demo.md) step 5.1).
One experiment goes past it.

sofka / k9s: `:pods otel-demo`, `s` on `kafka`.

### 5.3 The ScaledObject

**Change:** scale Deployment `accounting` between 1 and 3 replicas on the
`accounting` group's lag on `orders`.

**Write `apps/base/otel-demo/scaledobject.yaml`**
```yaml
# apps/base/otel-demo/scaledobject.yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: accounting
  namespace: otel-demo
spec:
  scaleTargetRef:
    name: accounting
  minReplicaCount: 1
  maxReplicaCount: 3
  cooldownPeriod: 60
  triggers:
    - type: kafka
      metadata:
        bootstrapServers: kafka.otel-demo.svc:9092
        consumerGroup: accounting
        topic: orders
        lagThreshold: "10"
```

| Field | Why |
| --- | --- |
| `spec.scaleTargetRef.name` | The Deployment to scale |
| `spec.cooldownPeriod` | Seconds after the last active trigger before scaling to `minReplicaCount` |
| `triggers[kafka].metadata.lagThreshold` | Target lag per replica: the HPA aims for this |

```bash
git pull
git add apps/base/otel-demo/scaledobject.yaml
git commit -m "Scale accounting on Kafka lag"
git push
flux --context k3d-dev reconcile kustomization apps-base --with-source
```

## 6. Verify

```bash
kubectl --context k3d-dev get scaledobjects,hpa -n otel-demo
```

Expected: ScaledObject `accounting` `READY True`, and an HPA
`keda-hpa-accounting` that KEDA created from it.

sofka / k9s: `:scaledobjects otel-demo`, then `:hpa otel-demo`. sofka
extra ([refresher 0](00-tools.md)): `X` on the ScaledObject if it isn't ready.

## 7. Experiment

Keep these running, each in its own terminal:

```bash
kubectl --context k3d-dev -n otel-demo get hpa keda-hpa-accounting -w   # terminal 1
kubectl --context k3d-dev -n keda logs deploy/keda-operator -f          # terminal 2
```

sofka / k9s: `:hpa otel-demo`; `:pods keda`, `l` on `keda-operator`.
sofka extras: `T` on `accounting` timestamps each replica change, and
`ctrl-z` in the logs leaves only the errors.

Load, from the shop's UIs; nothing in Git:

| Try | Result |
| --- | --- |
| Raise the users at `/loadgen/`, or turn on `kafkaQueueProblems` in `/feature/` | The HPA's current value climbs past the target, and `accounting` scales out |
| Drop the load the same way | Scale-in after `cooldownPeriod` plus the HPA's own stabilisation |

Each row below is one commit to `apps/base/otel-demo/scaledobject.yaml`,
with the load up, then its revert. Try any you like.

| Change | Result |
| --- | --- |
| `lagThreshold: "2"` (from `"10"`) | Scales out much sooner |
| `maxReplicaCount: 6` (from 3) | Still 3 replicas: the `kafka` scaler stops at the partition count |
| `maxReplicaCount: 6` and `allowIdleConsumers: "true"` in the trigger's `metadata` | Up to 6 replicas, but the extra 3 get no partition, so lag falls no faster |
| `minReplicaCount: 0` (from 1) | Zero when idle. KEDA, not the HPA, takes it from 0 to 1; meanwhile orders wait in Kafka |

## 8. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Replicas flap between two values | helm-controller's drift detection and KEDA both set replicas | Ignore `/spec/replicas` for Deployments in the HelmRelease's `spec.driftDetection` ([refresher 10](10-flagger.md) step 5.5) |
| Two HPAs fight over `accounting` | An HPA of your own for the same Deployment | Delete it; KEDA owns the HPA |
| Never more than one replica, however high the lag | The topic has 1 partition: it was created before `KAFKA_NUM_PARTITIONS` was set | `kafka-topics.sh --alter --topic orders --partitions 3`, run like the commands in 5.2 |
| ScaledObject not ready, nothing scales | Wrong `bootstrapServers` or `consumerGroup`; it doesn't fail loudly | sofka's `X` on the ScaledObject shows its Ready message; the reason is in keda-operator's logs |
| `apps-base` stuck after the ScaledObject commit | KEDA's CRDs aren't installed yet | Commit KEDA first, wait for Ready |

## 9. Exercises

1. Explain the numbers in `describe hpa` (or `d`): target, current, and how
   KEDA turned lag into them.
2. Add a second trigger, `cron`, holding 2 replicas during "business hours".
   KEDA takes the maximum of all triggers.
3. Watch `accounting` scale while Chaos Mesh ([refresher 16](16-chaos.md))
   kills its pods.
4. Harder: the same scaling from a `prometheus` trigger on the demo's own
   Kafka metrics instead of the `kafka` scaler, and compare how quickly each
   reacts.

## 10. Summary

- A ScaledObject turns an event source into an HPA that keda-operator owns.
- The `kafka` scaler scales on consumer-group lag; partitions cap useful
  replicas.
- Only KEDA scales to and from zero.
- [Refresher 14](14-karpenter.md) adds nodes when pods don't fit.

**Further reading**

- [KEDA: scaling Deployments](https://keda.sh/docs/latest/concepts/scaling-deployments/)
- [KEDA Apache Kafka scaler](https://keda.sh/docs/latest/scalers/apache-kafka/)
- [Flux HelmRelease drift detection](https://fluxcd.io/flux/components/helm/helmreleases/#drift-detection)
