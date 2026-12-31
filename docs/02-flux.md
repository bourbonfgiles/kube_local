# 2. Flux

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

Flux syncing this repo: the refresher 1 Gateway and podinfo coming from Git,
and, last, Cilium itself managed by Flux.

**From here on, Git is the only way to change the cluster.**

**Why:** from here on, Git is the only way into the cluster. You push, Flux
pulls and applies, and every change has a commit behind it.

![source-controller pulls GitRepository flux-system, kustomize-controller applies each Kustomization, helm-controller installs HelmRelease podinfo, and podinfo runs](images/02-flux.svg)

## 1. Concepts

### Controllers

Flux is a set of controllers that make the cluster match a Git repository.
Each does one job and talks to the others through custom resources:

| Controller | Kinds | Does |
| --- | --- | --- |
| source-controller | `GitRepository`, `OCIRepository`, `HelmRepository` | Fetches a repo or chart on an interval and stores it as an artifact inside the cluster |
| kustomize-controller | `Kustomization` | Applies every manifest under a path in an artifact, deletes what was removed (`prune`), reports health |
| helm-controller | `HelmRelease` | Installs and upgrades a chart with given values, the way `helm upgrade --install` would |
| notification-controller | `Provider`, `Alert`, `Receiver` | Sends events out (Slack, Discord), takes webhooks in |
| image-reflector-controller | `ImageRepository`, `ImagePolicy` | Scans a registry's tags and picks one ([refresher 9](09-image-promotion.md)) |
| image-automation-controller | `ImageUpdateAutomation` | Commits the picked tag back to Git ([refresher 9](09-image-promotion.md)) |

Everything runs on a loop: every `spec.interval`, each object is reconciled
again. That's what makes drift correct itself.

> [!NOTE]
> A Flux `Kustomization` is Flux's sync object: "apply this path". It isn't
> Kustomize, and nothing in this repo needs a `kustomization.yaml`:
> kustomize-controller generates one internally when a path has none.

### Repo layout

Bootstrap writes only `clusters/dev/flux-system/`. Every other file is yours.
`<component>` stands for each chart added in later refreshers:

**Example only: the pattern, nothing to create here**
```text
clusters/dev/
  flux-system/                 Written by bootstrap. Don't edit.
  infrastructure.yaml          Kustomizations infra-base, infra-dev (and later infra-dev-config)
  apps.yaml                    Kustomizations apps-base, apps-dev
infrastructure/
  base/<component>/            What every cluster gets
    namespace.yaml
    source.yaml                HelmRepository or OCIRepository
    release.yaml               HelmRelease
    values.yaml                ConfigMap <component>-values-base
    route.yaml                 HTTPRoute, hostname <component>.${CLUSTER_DOMAIN}
  dev/<component>/             Only what differs on this cluster, named after clusters/dev
    values.yaml                ConfigMap <component>-values-dev
  dev-config/<component>/      Objects only this cluster has, whose CRDs come from a chart (refresher 4)
apps/
  base/<app>/, dev/<app>/      The same split for applications
```

`base/` is not EKS and not k3d: it's every cluster. The overlay is named
after the folder under `clusters/`, as in Flux's own example repo. An EKS
cluster would get `clusters/eks/` pointing at the same `base/` folders plus
`infrastructure/eks/` and `apps/eks/`. Nothing in `base/` changes.

| Put the file in | When |
| --- | --- |
| `base/` | Every cluster has the object, even when one field differs: make that field a variable |
| `dev/` | The object itself is specific to this cluster: the private CA's issuer, the KWOK build of Karpenter, the k3d registry |

### Layers

Kustomization `flux-system` applies `clusters/dev/`, which holds one
Kustomization per layer. Each points at a folder and can wait for another
with `spec.dependsOn`:

![Kustomization layers: flux-system, then infra-base, then infra-dev and apps-base, then apps-dev after apps-base](images/02-layers.svg)

Add each layer when its folder has its first file: kustomize-controller
can't apply a path that isn't in Git.

### Cluster variables

The base layers set variables in `spec.postBuild.substitute`, and
kustomize-controller replaces `${CLUSTER_NAME}` and `${CLUSTER_DOMAIN}` in
every file under their path before applying it:

**Example only: the block both base layers carry**
```yaml
  postBuild:
    substitute:
      CLUSTER_NAME: dev
      CLUSTER_DOMAIN: kube.internal
```

| Variable | Used for | On EKS |
| --- | --- | --- |
| `CLUSTER_NAME` | The overlay ConfigMap a base HelmRelease reads: `podinfo-values-${CLUSTER_NAME}` | `eks`, so it reads `podinfo-values-eks` |
| `CLUSTER_DOMAIN` | Hostnames on routes, the Gateway and Canaries: `podinfo.${CLUSTER_DOMAIN}` | Your real domain |
| `CLUSTER_ISSUER` | Added in [refresher 4](04-cert-manager.md) on `infra-base`: the cert-manager issuer the Gateway names | An ACME issuer |

> [!WARNING]
> An unset variable becomes an empty string, not an error: a typo gives
> `podinfo.` as a hostname. Only `${...}` is substituted; write `$${...}` to
> keep one literally. A bare `$`, such as `$imagepolicy`, is left alone.

### Chart values

By hand, values are files and a later `-f` wins:

**Example only: don't run it**
```bash
helm upgrade --install podinfo ... -f values-base.yaml -f values-dev.yaml
```

A HelmRelease can't read a values file from Git, so each file's contents go
into a ConfigMap under the key `values.yaml`, and the HelmRelease lists them
in `spec.valuesFrom` in the same order:

| By hand | With Flux |
| --- | --- |
| `-f values-base.yaml` | ConfigMap `podinfo-values-base` in `apps/base/podinfo/values.yaml` |
| `-f values-dev.yaml` | ConfigMap `podinfo-values-dev` in `apps/dev/podinfo/values.yaml`, listed in base as `podinfo-values-${CLUSTER_NAME}` |
| `--set image.tag=...` | HelmRelease `spec.values`, merged last, so it wins over every ConfigMap |

- The ConfigMaps must be in the HelmRelease's namespace.
- The label `reconcile.fluxcd.io/watch: Enabled` makes helm-controller
  upgrade as soon as a ConfigMap changes, instead of at the next `interval`.

## 2. On EKS

The same. Flux is installed with `flux bootstrap` exactly as here; it isn't
an EKS add-on. The difference is credentials: on EKS, source-controller and
image-reflector-controller would use IAM roles for ECR and KMS instead of
tokens and keys.

## 3. Prerequisites

![Prerequisites: the platform from bootstrap.sh with nothing left from refresher 1, and refresher 1's gateway.yaml; flux, kubectl, helm, git, jq, sofka or k9s and a GitHub token on your machine](images/02-prerequisites.svg)

The Gateway file is kept from [refresher 1](01-cilium.md); the token is made in step 5.1 and not kept. Tools from [refresher 0](00-tools.md). Check the cluster:

```bash
flux --context k3d-dev check --pre
```

Expected: every check passes.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. It's Flux without Git, to show what bootstrap
> adds.

Flux's objects work without Git: install the controllers, then apply a
source and a HelmRelease yourself.

**Example only: don't run it**
```bash
flux --context k3d-dev install
kubectl --context k3d-dev apply -f podinfo.yaml
```

**Example only: don't write it**
```yaml
# podinfo.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: OCIRepository
metadata:
  name: podinfo
  namespace: flux-system
spec:
  interval: 1h
  url: oci://ghcr.io/stefanprodan/charts/podinfo
  ref:
    tag: 6.7.1
  layerSelector:
    mediaType: application/vnd.cncf.helm.chart.content.v1.tar+gzip
    operation: copy
---
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: podinfo
  namespace: flux-system
spec:
  interval: 5m
  releaseName: podinfo
  targetNamespace: podinfo
  install:
    createNamespace: true
  chartRef:
    kind: OCIRepository
    name: podinfo
  values:
    ui:
      message: hello from helm-controller
```

helm-controller installs and upgrades the chart, but every change is another
`kubectl apply` from someone's laptop, and nothing records it. The rest of
this refresher makes Git the only way in.

## 5. Configure

| Kind | Name | File |
| --- | --- | --- |
| Flux itself, GitRepository, Kustomization | `flux-system` | `clusters/dev/flux-system/`, written by bootstrap |
| Kustomizations | `infra-base`, `infra-dev` | `clusters/dev/infrastructure.yaml` |
| Kustomizations | `apps-base`, `apps-dev` | `clusters/dev/apps.yaml` |
| Namespace, Gateway | `gateway`, `web` | `infrastructure/base/gateway/gateway.yaml` |
| Namespace, OCIRepository, HelmRelease, ConfigMap, HTTPRoute | `podinfo` | `apps/base/podinfo/` |
| ConfigMap | `podinfo-values-dev` | `apps/dev/podinfo/values.yaml` |
| HelmRepository, HelmRelease, ConfigMap | `cilium` in `kube-system` | `infrastructure/base/cilium/` |
| ConfigMap | `cilium-values-dev` | `infrastructure/dev/cilium/values.yaml` |

### 5.1 A token for bootstrap

**Problem:** bootstrap must add a deploy key to the repo and push its first
commit, which needs GitHub API access once.

**Change:** a short-lived fine-grained token. From then on Flux uses the
deploy key, kept in Secret `flux-system/flux-system`; the token isn't stored
anywhere.

On GitHub: **Settings → Developer settings → Personal access tokens →
Fine-grained tokens → Generate new token**.

| Field | Value |
| --- | --- |
| Token name | `flux-bootstrap-k3d-dev` |
| Expiration | 7 days |
| Resource owner | `bourbonfgiles` |
| Repository access | Only select repositories: `kube_local` |
| Administration | Read and write: creates the deploy key |
| Contents | Read and write: pushes `clusters/dev/flux-system/` |
| Metadata | Read-only (GitHub adds it) |

Read it into the shell without echoing it or leaving it in history:

```bash
read -rs 'GITHUB_TOKEN?GitHub token: ' && export GITHUB_TOKEN
```

### 5.2 Bootstrap

**Change:** bootstrap installs the controllers, commits them to this repo,
and points them at it, so Flux manages itself from Git.

```bash
flux bootstrap github --context k3d-dev \
  --owner bourbonfgiles --repository kube_local --personal --private=false \
  --branch master --path clusters/dev \
  --components-extra image-reflector-controller,image-automation-controller \
  --read-write-key
```

| Flag | Why |
| --- | --- |
| `--path clusters/dev` | Kustomization `flux-system` applies everything under this folder. It's the entry point. Relative to the repo root. |
| `--components-extra ...` | The image controllers for refresher 9. Adding them later means bootstrapping again, until refresher 6 makes them a list in Git. |
| `--read-write-key` | The deploy key can push, also for refresher 9. A read-only key isn't upgraded in place. |

Then drop the token and fetch bootstrap's commit:

```bash
unset GITHUB_TOKEN
git pull
kubectl --context k3d-dev -n flux-system get secret flux-system
```

The Secret is the deploy key; the same key shows under the repo's
**Settings → Deploy keys**. Bootstrap committed `clusters/dev/flux-system/`:

| File | Holds |
| --- | --- |
| `gotk-components.yaml` | Flux's controllers and CRDs |
| `gotk-sync.yaml` | GitRepository `flux-system` for this repo, and Kustomization `flux-system` applying `./clusters/dev` |

### 5.3 The Gateway, from Git

**Problem:** refresher 1's Gateway was applied by hand.

**Change:** copy it into `infrastructure/base/gateway/` and add the first
layer. Nothing but Kustomization files goes under `clusters/dev/`:
`flux-system` applies that folder directly, so anything else there skips the
layers.

```bash
mkdir -p infrastructure/base/gateway
cp ~/repos/personal/scratch/01/gateway.yaml infrastructure/base/gateway/
```

**Write `clusters/dev/infrastructure.yaml`**
```yaml
# clusters/dev/infrastructure.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra-base
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./infrastructure/base
  prune: true
  postBuild:
    substitute:
      CLUSTER_NAME: dev
      CLUSTER_DOMAIN: kube.internal
```

| Field | Why |
| --- | --- |
| `spec.retryInterval` | A failed apply retries after 1m instead of waiting the full `interval` |
| `spec.prune` | Objects removed from Git are deleted from the cluster |
| `spec.postBuild.substitute` | The [cluster variables](#cluster-variables) |

```bash
git add clusters/dev/infrastructure.yaml infrastructure/
git commit -m "Add infra-base with the Gateway"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get kustomizations,gateways -A
```

Expected: Kustomization `infra-base` Ready, and Gateway `web` back, from Git.

sofka / k9s: `:kustomizations all`, then `:gateways all`.

### 5.4 podinfo

**Change:** six files: base gets the namespace, chart source, HelmRelease,
shared values and route; dev gets only its message.

```bash
mkdir -p apps/base/podinfo apps/dev/podinfo
```

**Write `apps/base/podinfo/namespace.yaml`**
```yaml
# apps/base/podinfo/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: podinfo
```

**Write `apps/base/podinfo/source.yaml`**
```yaml
# apps/base/podinfo/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: OCIRepository
metadata:
  name: podinfo
  namespace: podinfo
spec:
  interval: 1h
  url: oci://ghcr.io/stefanprodan/charts/podinfo
  ref:
    tag: 6.7.1
  layerSelector:
    mediaType: application/vnd.cncf.helm.chart.content.v1.tar+gzip
    operation: copy
```

**Write `apps/base/podinfo/release.yaml`**
```yaml
# apps/base/podinfo/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: podinfo
  namespace: podinfo
spec:
  interval: 10m
  chartRef:
    kind: OCIRepository
    name: podinfo
  valuesFrom:
    - kind: ConfigMap
      name: podinfo-values-base
    - kind: ConfigMap
      name: podinfo-values-${CLUSTER_NAME}
```

**Write `apps/base/podinfo/values.yaml`**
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

**Write `apps/base/podinfo/route.yaml`**
```yaml
# apps/base/podinfo/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: podinfo
  namespace: podinfo
spec:
  parentRefs:
    - name: web
      namespace: gateway
  hostnames: ["podinfo.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: podinfo
          port: 9898
```

**Write `apps/dev/podinfo/values.yaml`**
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
```

The HTTPRoute is in base: every cluster routes podinfo, and only its
hostname differs, through `${CLUSTER_DOMAIN}`.

### 5.5 The apps layers

**Change:** Kustomizations `apps-base` and `apps-dev`. `apps-base` waits on
`infra-base` (it needs the Gateway); `apps-dev` waits on `apps-base` (it
needs the namespace).

**Write `clusters/dev/apps.yaml`**
```yaml
# clusters/dev/apps.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: apps-base
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  dependsOn:
    - name: infra-base
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./apps/base
  prune: true
  postBuild:
    substitute:
      CLUSTER_NAME: dev
      CLUSTER_DOMAIN: kube.internal
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: apps-dev
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  dependsOn:
    - name: apps-base
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./apps/dev
  prune: true
```

### 5.6 Cilium under Flux

**Problem:** the Gateway in Git names `gatewayClassName: cilium`, but Cilium
itself was installed by `bootstrap.sh` with `helm`. A repo that holds the
Gateway but not Cilium can't rebuild a working cluster, and later refreshers
change Cilium's values through Git (Hubble metrics in refresher 7).

**Change:** a HelmRelease with the same release name and namespace. It
upgrades the existing `cilium` release instead of installing a second one,
so Cilium's chart version and values come from Git from then on.

| File | Contents |
| --- | --- |
| `clusters/dev/infrastructure.yaml` | Adds Kustomization `infra-dev` |
| `infrastructure/base/cilium/source.yaml` | HelmRepository `cilium` in `kube-system` |
| `infrastructure/base/cilium/release.yaml` | HelmRelease `cilium` in `kube-system`, chart `1.20.3` |
| `infrastructure/base/cilium/values.yaml` | ConfigMap `cilium-values-base`: settings you'd also use on EKS |
| `infrastructure/dev/cilium/values.yaml` | ConfigMap `cilium-values-dev`: k3d-only settings, plus `k8sServiceHost` from ConfigMap `cluster-vars` |

**Replace `clusters/dev/infrastructure.yaml`**

Before:
```yaml
# clusters/dev/infrastructure.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra-base
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./infrastructure/base
  prune: true
  postBuild:
    substitute:
      CLUSTER_NAME: dev
      CLUSTER_DOMAIN: kube.internal
```

After:
```yaml
# clusters/dev/infrastructure.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra-base
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./infrastructure/base
  prune: true
  postBuild:
    substitute:
      CLUSTER_NAME: dev
      CLUSTER_DOMAIN: kube.internal
# ── new ──
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra-dev
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  dependsOn:
    - name: infra-base
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./infrastructure/dev
  prune: true
  postBuild:
    substituteFrom:
      - kind: ConfigMap
        name: cluster-vars
# ── end new ──
```

**Write `infrastructure/base/cilium/source.yaml`**
```yaml
# infrastructure/base/cilium/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: cilium
  namespace: kube-system
spec:
  interval: 1h
  url: https://helm.cilium.io
```

**Write `infrastructure/base/cilium/release.yaml`**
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

**Write `infrastructure/base/cilium/values.yaml`**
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

**Write `infrastructure/dev/cilium/values.yaml`**
```yaml
# infrastructure/dev/cilium/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: cilium-values-dev
  namespace: kube-system
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    # kube-proxy is disabled, so Cilium needs the API server address directly.
    # The server node's IP, from ConfigMap cluster-vars (bootstrap.sh): a name
    # would need Podman's DNS, which can lag at start and leave the operator
    # without Gateway API.
    k8sServiceHost: ${K8S_SERVICE_HOST}
    k8sServicePort: 6443

    # Native routing would need pod CIDR routes on every node; k3d doesn't add them.
    routingMode: tunnel
    tunnelProtocol: vxlan

    # Stands in for a cloud load balancer. Inert until lb-ipam.yaml is applied.
    l2announcements:
      enabled: true

    # k3d nodes don't propagate mounts, so an auto-mounted cgroup2 never reaches the
    # agent and socket-LB hooks miss every pod. Use the node's own cgroup root.
    cgroup:
      autoMount:
        enabled: false
      hostRoot: /sys/fs/cgroup

    operator:
      replicas: 1

    # Cilium's default mode: its operator gives each node a pod range. Its default
    # pool, 10.0.0.0/8, overlaps the node network, so use k3s's pod range.
    ipam:
      mode: cluster-pool
      operator:
        clusterPoolIPv4PodCIDRList: ["10.42.0.0/16"]
```

The ConfigMaps hold what `bootstrap.sh` installed, except `k8sServiceHost`:
the server node's IP depends on the cluster, not on Git. `bootstrap.sh` saved
it in ConfigMap `flux-system/cluster-vars` and passed it with `--set`. Here
kustomize-controller fills `${K8S_SERVICE_HOST}` from that ConfigMap
(Kustomization `infra-dev`, `spec.postBuild.substituteFrom`), so a rebuilt
cluster with a different IP needs no commit.

| Field | Why |
| --- | --- |
| `spec.postBuild.substituteFrom` | Each key of `cluster-vars` replaces `${KEY}` in every manifest under `./infrastructure/dev` before it's applied. |
| The IP, not `k3d-dev-serverlb` | The name needs Podman's DNS, which can lag when `kube-up` starts the nodes. If the operator can't reach the API server when it starts, it decides the Gateway API CRDs are missing and every HTTPS route fails until it restarts. |

From now on these ConfigMaps are the only copy of Cilium's values.
`bootstrap.sh` reads them, and the chart version from `release.yaml`, so a
fresh cluster starts with what helm-controller would install.

## 6. Deploy

### 6.1 podinfo

```bash
git add clusters/dev/apps.yaml apps/
git commit -m "Add podinfo"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev wait kustomization/apps-dev -n flux-system --for=condition=Ready --timeout=5m
```

`reconcile ... --with-source` fetches Git now instead of at the next 1m poll;
`wait` blocks until the last layer is Ready.

### 6.2 Cilium

First compare what's installed with what you're about to commit. The two
ConfigMaps merged must give exactly this:

```bash
helm --kube-context k3d-dev get values cilium -n kube-system
```

Then:

```bash
git add clusters/dev/infrastructure.yaml infrastructure/
git commit -m "Cilium under Flux"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get helmreleases -n kube-system -w
```

> [!WARNING]
> Wrong Cilium values take the cluster network down, and with it Flux's
> ability to fix them. `bootstrap.sh` installs the values in your clone, so
> fix Git first. If the bad change is your last commit:
>
> ```bash
> flux --context k3d-dev suspend helmrelease cilium -n kube-system
> git revert --no-edit -m 1 HEAD   # HEAD is the PR's merge commit
> overlays/local/bootstrap.sh
> git push
> ```
>
> Then hand Cilium back to Flux:
>
> ```bash
> flux --context k3d-dev resume helmrelease cilium -n kube-system
> kubectl --context k3d-dev get helmreleases -n kube-system -w
> ```

## 7. Verify

```bash
kubectl --context k3d-dev get kustomizations -n flux-system
curl -s -H 'Host: podinfo.kube.internal' http://10.89.0.200/ | jq .message
helm --kube-context k3d-dev history cilium -n kube-system
```

Expected:

- Kustomizations `flux-system`, `infra-base`, `infra-dev`, `apps-base` and
  `apps-dev` all Ready.
- `"k3d"`: the message from the dev ConfigMap, through the HTTPRoute from
  base with `podinfo.kube.internal` substituted in.
- A new `cilium` revision with the same values, made by helm-controller.

sofka / k9s: `:helmreleases all`.

### Asking Flux what it did

| Question | Command | sofka / k9s |
| --- | --- | --- |
| Where did this object come from? | `flux --context k3d-dev trace -n podinfo deployment podinfo` | sofka `:gitops` on it; k9s `Shift-q` (plugin) |
| What does a Kustomization own? | `flux --context k3d-dev tree kustomization apps-base` | |
| What would this push change? | `flux --context k3d-dev diff kustomization apps-base --path apps/base` | |
| What happened, in order? | `flux --context k3d-dev events -A` | `:events flux-system` |
| Which Helm revision is live? | `helm --kube-context k3d-dev history podinfo -n podinfo` | sofka `⏎` on the HelmRelease; k9s `:helm` |
| Why isn't it Ready? | `flux --context k3d-dev get all -A --status-selector ready=false` | sofka `ctrl-z`, then `X` |

## 8. Experiment: Helm drift

The one behaviour that surprises Argo CD users. Later refreshers need the
result, so do both steps.

### 8.1 helm-controller ignores drift by default

No file change:

```bash
kubectl --context k3d-dev -n podinfo delete service podinfo
kubectl --context k3d-dev -n podinfo get service podinfo
```

Expected: the Service stays gone, and `curl` through the Gateway fails. By
default helm-controller only checks for changes to the HelmRelease and its
values, not to the objects the chart installed.

### 8.2 Turn on drift detection

**Change:** `spec.driftDetection.mode: enabled`, so helm-controller compares
the cluster with the release on every reconcile and corrects it.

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
  chartRef:
    kind: OCIRepository
    name: podinfo
  valuesFrom:
    - kind: ConfigMap
      name: podinfo-values-base
    - kind: ConfigMap
      name: podinfo-values-${CLUSTER_NAME}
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
  # ── new ──
  driftDetection:
    mode: enabled
  # ── end new ──
  chartRef:
    kind: OCIRepository
    name: podinfo
  valuesFrom:
    - kind: ConfigMap
      name: podinfo-values-base
    - kind: ConfigMap
      name: podinfo-values-${CLUSTER_NAME}
```

```bash
git add apps/base/podinfo/release.yaml
git commit -m "podinfo: drift detection"
git push
flux --context k3d-dev reconcile kustomization apps-base --with-source
kubectl --context k3d-dev -n podinfo get service podinfo
```

Expected: the Service is back. Delete it again, then reconcile the
HelmRelease rather than wait the 10m interval:

```bash
kubectl --context k3d-dev -n podinfo delete service podinfo
flux --context k3d-dev reconcile helmrelease podinfo -n podinfo
kubectl --context k3d-dev -n podinfo get service podinfo
```

Drift detection stays on from here; later refreshers expect it.

Undo is `git revert`, pushed: each revert is a new Helm revision, not a Helm
rollback.

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Nothing happens after a commit | The GitRepository reads GitHub, not your checkout | `git push`, then `flux --context k3d-dev reconcile kustomization flux-system --with-source` |
| A new chart's first install logs `ValuesError: could not resolve ConfigMap chart values reference '<ns>/<name>-values-dev' ... not found` for about 30 seconds | `infra-base` applies the HelmRelease; `infra-dev` applies the dev ConfigMap only once `infra-base` is Ready. helm-controller retries, and upgrades never hit it. | Wait. If it outlasts `infra-dev` going Ready, the dev ConfigMap's file is missing from `infrastructure/dev/<component>/`, or its name doesn't match |
| A Kustomization fails with `no matches for kind` | It applies an object whose CRD comes from a chart that isn't installed yet. If the chart's dependencies are in the same Kustomization, they wait on each other forever. | Give such objects their own layer ([refresher 4](04-cert-manager.md)) |
| A hostname comes out as `podinfo.` | A `${...}` variable is unset or mistyped: it becomes an empty string | Check the name against `spec.postBuild.substitute` |
| `git push` is rejected | Flux committed to `master` (bootstrap now, image automation in refresher 9) | `git pull`, then push |

## 10. Coming from Argo CD

| Argo CD | Flux |
| --- | --- |
| `Application` (Git path) | `GitRepository` + `Kustomization` |
| `Application` (Helm) | `HelmRepository` / `OCIRepository` + `HelmRelease` |
| App of apps | A `Kustomization` whose path holds more `Kustomization`s, as `clusters/dev/` does |
| Sync waves | `dependsOn` |
| Self-heal | Default for manifests, at `interval`; `driftDetection` for HelmReleases |
| Disable auto-sync | `suspend: true` in Git, or `flux suspend` (itself drift Flux won't revert) |
| UI diff | `flux diff kustomization` |
| Argo Rollouts | Flagger ([refresher 10](10-flagger.md)) |
| Argo CD Image Updater | Image automation controllers ([refresher 9](09-image-promotion.md)) |

How they behave differently:

| | Argo CD | Flux |
| --- | --- | --- |
| Drift | Self-heal reverts any managed object, Helm or not, on its next comparison | A Kustomization re-applies plain manifests at its `interval` (10m here). A HelmRelease ignores drift in what Helm installed unless `driftDetection.mode: enabled` |
| Change detection | Watches live state | Polls Git at the GitRepository `interval` (1m here) and re-applies on a timer |
| Helm | Renders the chart itself; no Helm release exists | A real Helm release: `helm list`, `helm history` and Helm hooks all apply |
| Ordering | Sync waves within an app | `dependsOn` between Kustomizations or HelmReleases |
| Health | Built-in health checks per kind | `Ready` conditions; `wait: true` or `healthChecks` on a Kustomization to gate `dependsOn` |
| Multi-tenancy | Projects | Kustomization `serviceAccountName`, namespaced Flux objects |

## 11. Summary

- source-controller fetches, kustomize-controller applies paths,
  helm-controller installs charts; all on an interval.
- `clusters/dev/` holds one Kustomization per layer; `base/` is every
  cluster, `dev/` only this one; values are ConfigMaps in `valuesFrom`.
- Cilium, the Gateway and podinfo all come from Git, and HelmRelease drift
  detection is on.
- [Refresher 3](03-external-dns.md) makes every route's hostname resolve.

**Further reading**

- [Flux components](https://fluxcd.io/flux/components/)
- [Bootstrap with GitHub](https://fluxcd.io/flux/installation/bootstrap/github/)
- [Kustomization reference](https://fluxcd.io/flux/components/kustomize/kustomizations/)
- [HelmRelease reference](https://fluxcd.io/flux/components/helm/helmreleases/)
