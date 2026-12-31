# 14. Karpenter on simulated nodes

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

Karpenter creating and removing nodes as pods come and go, making the same
decisions it would on EKS, on fake nodes that cost nothing.

**Pods ask for capacity; Karpenter creates nodes to fit them, then removes them.**

**Why:** Karpenter is the node autoscaler on most EKS clusters. NodePools
and disruption behave the same here, without paying for instances.

![Pending pods, Karpenter picks instance types, a NodeClaim, the KWOK provider delivers a Node, the scheduler binds the pods; later, consolidation removes underused nodes](images/14-karpenter.svg)

## 1. Concepts

When pods can't be scheduled, Karpenter works out what nodes would fit them,
picks the cheapest instance types that do, and creates them. When nodes are
underused, it moves pods off and removes them (**consolidation**). Unlike
the Cluster Autoscaler, it doesn't scale fixed node groups: it chooses each
node's shape per decision.

| Kind | Says |
| --- | --- |
| `NodePool` | What nodes may be created: requirements (arch, zones, instance families), taints, a CPU/memory limit, and disruption rules |
| `NodeClass` | Cloud-specific settings for those nodes. `EC2NodeClass` on AWS (AMI, subnets, security groups); `KWOKNodeClass` here |
| `NodeClaim` | One node Karpenter decided to create. It becomes a Node once the provider delivers it |

**KWOK** (Kubernetes WithOut Kubelet) fakes nodes: they register, report
capacity and show pods as running, but nothing actually runs. Karpenter's
KWOK provider uses it in place of EC2, with a catalogue of made-up instance
types.

> [!IMPORTANT]
> This is the one refresher without a published chart or image. There's no
> released KWOK build of Karpenter: you build its image from source with
> `ko`, push it to the local registry, and helm-controller installs the
> chart from Karpenter's Git repository.

## 2. On EKS

Karpenter with the AWS provider, its published chart, an EC2NodeClass, and
an IAM role to launch instances. The NodePool and disruption behaviour
learnt here carry over unchanged.

## 3. Prerequisites

![Prerequisites: Flux and Kustomization infra-dev-config (refresher 4), the local registry (refresher 8); git, go, ko, kwok, make, skopeo, jq, kubectl, helm, flux, sofka or k9s](images/14-prerequisites.svg)

From [refresher 4](04-cert-manager.md) and [refresher 8](08-registry.md); tools from [refresher 0](00-tools.md). Check them:

```bash
kubectl --context k3d-dev get kustomization infra-dev-config -n flux-system
curl -s localhost:5050/v2/_catalog | jq
```

Expected: `infra-dev-config` Ready, and the registry answering.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Flux installs the chart from Karpenter's Git repo
> below.

By hand, the chart installs from the clone, with the CRDs first and the
build's tag and digest on the command line:

**Example only: don't run it**
```bash
kubectl --context k3d-dev apply -f ~/repos/personal/karpenter/kwok/charts/crds
helm --kube-context k3d-dev upgrade --install karpenter ~/repos/personal/karpenter/kwok/charts -n kube-system \
  --skip-crds -f ~/repos/personal/karpenter/karpenter-values.yaml \
  --set controller.image.tag="$KARPENTER_VERSION" \
  --set controller.image.digest="$DIGEST"
```

`karpenter-values.yaml` holds the Makefile's `HELM_OPTS` and `install-kwok`
settings:

**Example only: it goes in a ConfigMap below**
```yaml
# ~/repos/personal/karpenter/karpenter-values.yaml
logLevel: debug
settings:
  preferencePolicy: Ignore
  featureGates:
    nodeRepair: true
    capacityBuffer: true
    staticCapacity: true
controller:
  image:
    repository: k3d-registry.localhost:5000/karpenter/kwok   # the name pods pull by
  resources:
    requests: {cpu: 500m, memory: 512Mi}
    limits: {memory: 1Gi}
```

## 5. Configure

Everything is local: on EKS the AWS provider's published chart replaces it.

| Kind | Name | File or command |
| --- | --- | --- |
| KWOK controller | | `make install-kwok`, step 5.2; again after a rebuild |
| Image | `karpenter/kwok` | `ko build`, step 5.3; again after a rebuild |
| GitRepository | `kube-system/karpenter` | `infrastructure/dev/karpenter/source.yaml` |
| HelmRelease | `kube-system/karpenter` | `infrastructure/dev/karpenter/release.yaml` |
| ConfigMap | `kube-system/karpenter-values-dev` | `infrastructure/dev/karpenter/values.yaml` |
| CustomResourceDefinition | `kwoknodeclasses.karpenter.kwok.sh` | `infrastructure/dev/karpenter/kwoknodeclass-crd.yaml` |
| KWOKNodeClass, NodePool | `default` | `infrastructure/dev-config/karpenter/nodepool.yaml` |
| Alert, changed | `flux-system/discord` | `infrastructure/dev-config/flux/notifications.yaml`: GitRepository in `kube-system` |

Steps 5.1 to 5.3 work on a clone of Karpenter in
`~/repos/personal/karpenter`. Its Makefile uses the *current* context, so
set it first:

```bash
kubectl config use-context k3d-dev
git clone https://github.com/kubernetes-sigs/karpenter ~/repos/personal/karpenter
```

### 5.1 A version that supports Kubernetes 1.36

**Change:** check out the newest release tag that supports 1.36.

```bash
git -C ~/repos/personal/karpenter tag --sort=-v:refname | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head
KARPENTER_VERSION=$(git -C ~/repos/personal/karpenter tag --sort=-v:refname | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -1)
echo "$KARPENTER_VERSION"
```

Check the compatibility matrix in its docs supports 1.36 at that version. If
it doesn't, set `KARPENTER_VERSION` to one from the list that does. Then:

```bash
git -C ~/repos/personal/karpenter checkout "$KARPENTER_VERSION"
```

### 5.2 The KWOK controller

**Change:** install the controller that fakes nodes.

```bash
make -C ~/repos/personal/karpenter install-kwok
```

### 5.3 Build and push the image

**Change:** build Karpenter's KWOK provider, tagged with the Karpenter
version, and push it to the local registry. `DIGEST` pins it.

```bash
cd ~/repos/personal/karpenter   # ko builds the Go module it's in
KO_DOCKER_REPO=localhost:5050/karpenter ko build -B --tags "$KARPENTER_VERSION" \
  --insecure-registry sigs.k8s.io/karpenter/kwok
DIGEST=$(skopeo inspect --tls-verify=false \
  docker://localhost:5050/karpenter/kwok:"$KARPENTER_VERSION" | jq -r .Digest)
echo "$DIGEST"
cd ~/repos/personal/kube_local
```

### 5.4 The chart, from Git

**Change:** a GitRepository at the tag from 5.1, a values ConfigMap with the
values above plus the image's tag and digest, a HelmRelease on
`./kwok/charts`, and one CRD.

helm-controller installs the chart's `crds/` itself, except KWOKNodeClass's:
in the repo that file is a symlink, and source-controller leaves symlinks out
of its artifact. Without it, `infra-dev-config` fails with `no matches for
kind "KWOKNodeClass"`.

The tag and digest come from your build, so set them again (a new shell
loses them) and write the source and values from them:

```bash
KARPENTER_VERSION=$(git -C ~/repos/personal/karpenter describe --tags --exact-match)
DIGEST=$(skopeo inspect --tls-verify=false \
  docker://localhost:5050/karpenter/kwok:"$KARPENTER_VERSION" | jq -r .Digest)
mkdir -p infrastructure/dev/karpenter
cp ~/repos/personal/karpenter/kwok/apis/crds/karpenter.kwok.sh_kwoknodeclasses.yaml \
  infrastructure/dev/karpenter/kwoknodeclass-crd.yaml
```

**Write `infrastructure/dev/karpenter/source.yaml`**
```bash
cat > infrastructure/dev/karpenter/source.yaml <<EOF
# infrastructure/dev/karpenter/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: GitRepository
metadata:
  name: karpenter
  namespace: kube-system
spec:
  interval: 1h
  url: https://github.com/kubernetes-sigs/karpenter
  ref:
    tag: ${KARPENTER_VERSION}
EOF
```

**Write `infrastructure/dev/karpenter/values.yaml`**
```bash
cat > infrastructure/dev/karpenter/values.yaml <<EOF
# infrastructure/dev/karpenter/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: karpenter-values-dev
  namespace: kube-system
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    logLevel: debug
    settings:
      preferencePolicy: Ignore
      featureGates:
        nodeRepair: true
        capacityBuffer: true
        staticCapacity: true
    controller:
      image:
        repository: k3d-registry.localhost:5000/karpenter/kwok   # the name pods pull by
        tag: ${KARPENTER_VERSION}
        digest: ${DIGEST}
      resources:
        requests: {cpu: 500m, memory: 512Mi}
        limits: {memory: 1Gi}
EOF
```

Check the variables were filled in:

```bash
cat infrastructure/dev/karpenter/source.yaml infrastructure/dev/karpenter/values.yaml
```

The HelmRelease has nothing build-specific:

**Write `infrastructure/dev/karpenter/release.yaml`**
```yaml
# infrastructure/dev/karpenter/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: karpenter
  namespace: kube-system
spec:
  interval: 10m
  chart:
    spec:
      chart: ./kwok/charts
      sourceRef:
        kind: GitRepository
        name: karpenter
  valuesFrom:
    - kind: ConfigMap
      name: karpenter-values-dev
```

| Field | Why |
| --- | --- |
| `spec.chart.spec.chart` | A path inside the GitRepository, not a chart name |
| `controller.image.repository` | The name pods pull by; ko pushed to `localhost:5050`, the same registry |
| `controller.image.digest` | Pins the exact build |

### 5.5 A node class and a pool

**Change:** a KWOKNodeClass and a NodePool. The NodePool needs Karpenter's
CRDs, so it goes in Kustomization `infra-dev-config` ([refresher
4](04-cert-manager.md)).

```bash
mkdir -p infrastructure/dev-config/karpenter
```

**Write `infrastructure/dev-config/karpenter/nodepool.yaml`**
```yaml
# infrastructure/dev-config/karpenter/nodepool.yaml
apiVersion: karpenter.kwok.sh/v1alpha1
kind: KWOKNodeClass
metadata:
  name: default
---
apiVersion: karpenter.sh/v1
kind: NodePool
metadata:
  name: default
spec:
  template:
    spec:
      nodeClassRef:
        group: karpenter.kwok.sh
        kind: KWOKNodeClass
        name: default
      taints:
        - key: kwok
          effect: NoSchedule
      requirements:
        - key: kubernetes.io/arch
          operator: In
          values: [amd64]
  limits:
    cpu: 64
```

| Field | Why |
| --- | --- |
| `spec.template.spec.taints` | Keeps everything that doesn't ask for fake nodes off them |
| `spec.limits.cpu` | The most CPU the pool may create in total |

### 5.6 Failures to Discord

**Problem:** `kube-system` is in the Alert already, but only for Helm kinds.

**Change:** one line for GitRepositories in `kube-system`.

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
    - { kind: HelmRelease, name: "*", namespace: keda }
    - { kind: HelmRepository, name: "*", namespace: keda }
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
    # ── new ──
    - { kind: GitRepository, name: "*", namespace: kube-system }
    # ── end new ──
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
```

## 6. Deploy

```bash
git pull
git add infrastructure/
git commit -m "Karpenter with Flux"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get helmreleases -n kube-system karpenter -w
```

## 7. Verify

```bash
kubectl --context k3d-dev get nodepools
kubectl --context k3d-dev -n kube-system get deploy karpenter
```

Expected: NodePool `default` `READY True`, and Deployment `karpenter`
available. No NodeClaims yet: nothing has asked for a fake node.

sofka / k9s: `:nodepools`, `:pods kube-system`, `l` on `karpenter`.

## 8. Experiment

### 8.1 A test load

Full steps: every row in the table below needs it, and it leaves Git at the
end.

**Change:** Deployment `inflate`, 20 pods of 1 CPU, tolerating the `kwok`
taint. Its replica count is what makes Karpenter act.

```bash
mkdir -p apps/dev/inflate
```

**Write `apps/dev/inflate/inflate.yaml`**
```yaml
# apps/dev/inflate/inflate.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: inflate
  namespace: default
spec:
  replicas: 20
  selector:
    matchLabels:
      app: inflate
  template:
    metadata:
      labels:
        app: inflate
    spec:
      nodeSelector:
        karpenter.sh/nodepool: default
      tolerations:
        - key: kwok
          operator: Exists
          effect: NoSchedule
      containers:
        - name: pause
          image: registry.k8s.io/pause:3.10
          resources:
            requests:
              cpu: "1"
```

```bash
git pull
git add apps/dev/inflate/inflate.yaml
git commit -m "Karpenter test load: 20"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
flux --context k3d-dev reconcile kustomization apps-dev
kubectl --context k3d-dev get nodeclaims,nodes -w
```

Expected: NodeClaims appear, each becomes a Node, and the 20 pods run.

```bash
kubectl --context k3d-dev describe nodeclaims
```

Each NodeClaim shows the instance type Karpenter chose and why.

sofka / k9s: `:nodeclaims`, `:nodes`, `d` on a NodeClaim.

### 8.2 Changes worth knowing

Each row is one commit, then its revert. Rows change the NodePool in
`infrastructure/dev-config/karpenter/nodepool.yaml` and the `inflate`
replicas in `apps/dev/inflate/inflate.yaml`. Try any you like.

| Change | Result |
| --- | --- |
| `inflate` 20 → 2, default `consolidationPolicy` | `WhenEmptyOrUnderutilized`: nodes go, and pods may move to pack the rest |
| `disruption.consolidationPolicy: WhenEmpty`, `consolidateAfter: 30s`; 20 → 2 | Empty nodes go; half-empty ones stay |
| `limits.cpu: 8`; 20 replicas | Some pods stay `Pending`, and the NodePool's events say the limit was hit |
| `disruption.budgets: [{nodes: "1"}]`; 20 → 2 | Consolidation removes one node at a time |

> [!TIP]
> A sofka extra ([refresher 0](00-tools.md)): `X` on a node checks Ready,
> cordon, taints and pod capacity. On a fake node it shows the `kwok` taint,
> and during consolidation, the cordon Karpenter put on before draining it.

### 8.3 Remove the test load

**Change:** `inflate` leaves Git. With every row above reverted, the
NodePool is already 5.5's.

```bash
git pull
git rm -r apps/dev/inflate
git commit -m "Karpenter: drop the test load"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
flux --context k3d-dev reconcile kustomization apps-dev
kubectl --context k3d-dev get nodeclaims,nodes -w
```

Expected: `prune` deletes `inflate`, and Karpenter removes the empty nodes.

## 9. Troubleshooting

When pods stay `Pending`, find them, ask why, and see what each node has
promised and what Karpenter thinks:

```bash
kubectl --context k3d-dev -n default get pods --field-selector=status.phase=Pending
kubectl --context k3d-dev -n default describe pods -l app=inflate
kubectl --context k3d-dev describe nodes -l karpenter.sh/nodepool=default   # Allocated resources
kubectl --context k3d-dev -n kube-system logs deploy/karpenter -f
```

sofka / k9s: `ctrl-z` on `:pods default`, `d` on a pod or node;
`:pods kube-system`, `l` on `karpenter`. sofka extras: `X` on a pod, and
`:nodes` has `%CPU/R`.

| Symptom | Cause | Fix |
| --- | --- | --- |
| Karpenter pod in `ErrImagePull` for `localhost:5050/...` | The name ko pushes isn't the one pods pull | `controller.image.repository: k3d-registry.localhost:5000/karpenter/kwok` |
| Cilium's agent "running" on fake nodes | DaemonSets that tolerate every taint land there | Expected; ignore them |
| A real workload "running" on a fake node | It tolerates `kwok`, or has no taint to stop it | Keep the NodePool's taint; tolerate it only in test loads |
| Uninstall hangs | NodePools and NodeClaims have finalizers | Delete them before the HelmRelease |
| Karpenter crashes or ignores the NodePool | The Karpenter tag, its KWOK provider and Kubernetes 1.36 don't line up | Rebuild from a tag the compatibility matrix supports |
| Pods `Pending`, NodePool events mention a limit | `spec.limits.cpu` reached | Raise it, or lower replicas |

## 10. Exercises

1. Explain why Karpenter chose the instance types it did for 20 pods of
   1 CPU, then for 20 pods of 3 CPU.
2. Two NodePools with different `weight`s and requirements, and see which
   wins.
3. Spread `inflate` across zones with a `topologySpreadConstraint`, and watch
   Karpenter create nodes in each.
4. Harder: set `expireAfter: 5m` on the NodePool and watch drift and
   expiration replace nodes while a PodDisruptionBudget limits how many
   `inflate` pods can be down at once.

## 11. Summary

- Pending pods make Karpenter create NodeClaims sized to fit; underused
  nodes are consolidated away.
- A NodePool sets what may be created and how it's disrupted; the NodeClass
  is the provider's part.
- KWOK fakes the nodes; the image is built with `ko` and the chart comes
  from a GitRepository.
- [Refresher 15](15-minecraft.md) runs a stateful game server.

**Further reading**

- [Karpenter concepts](https://karpenter.sh/docs/concepts/)
- [Karpenter KWOK provider](https://github.com/kubernetes-sigs/karpenter/tree/main/kwok)
- [Karpenter disruption](https://karpenter.sh/docs/concepts/disruption/)
- [KWOK](https://kwok.sigs.k8s.io/)
