# 8. The registry (ECR stand-in)

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

Upstream images mirrored into the local registry, podinfo pulling from it,
and a clear picture of tags versus digests.

**A tag can move; a digest can't.**

**Why:** many teams mirror vendor images into ECR so clusters never pull
from the internet directly. Refresher 9 promotes images from this mirror, and
refresher 14 builds into it.

![skopeo copies the upstream podinfo image into the registry container, which nodes reach as k3d-registry.localhost:5000, and pods pull from it](images/08-registry.svg)

## 1. Concepts

A container registry stores images under names and serves them over the OCI
distribution API. The dotfiles create one next to the cluster: a CNCF
Distribution (`registry:2`) container outside k3d, so images survive
`k3d cluster delete`.

| Term | Means |
| --- | --- |
| Repository | A name, such as `podinfo` |
| Tag | A movable label on an image (`6.7.1`). Can be re-pointed. |
| Digest | The content hash (`sha256:...`). Can't change. |
| Manifest list | One digest standing for several architectures; the client picks its own |

One registry, two names:

| From | Name |
| --- | --- |
| Your machine | `localhost:5050` |
| Nodes and pods | `k3d-registry.localhost:5000` |

| ECR | Here |
| --- | --- |
| `<acct>.dkr.ecr.<region>.amazonaws.com/<repo>` | `localhost:5050/<repo>`, or `k3d-registry.localhost:5000/<repo>` in the cluster |
| IAM auth | None |
| TLS | Plain HTTP |
| Tag immutability | Not available |
| Scan on push, lifecycle policies | Not available |
| Pull-through cache | Not configured; you mirror by hand |

## 2. On EKS

ECR, with nodes pulling through their instance role and CI pushing through
an IAM role. Mirroring vendor images is usually an ECR pull-through cache
rule or a pipeline running the same `skopeo copy`.

## 3. Prerequisites

![Prerequisites: the registry container from dotfiles and podinfo from refresher 2; skopeo, curl, jq, kubectl, sofka or k9s](images/08-prerequisites.svg)

podinfo from [refresher 2](02-flux.md); tools from [refresher 0](00-tools.md). `skopeo` is in the Fedora Silverblue base image (`brew install skopeo` on macOS). Check the registry:

```bash
curl -s localhost:5050/v2/_catalog | jq
```

Expected: a JSON `repositories` list, even an empty one.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Below, podinfo's values in Git point at the
> mirror.

Nothing to install: the registry is already there. By hand a workload is
pointed at it with `--set`:

**Example only: don't run it**
```bash
helm --kube-context k3d-dev upgrade podinfo oci://ghcr.io/stefanprodan/charts/podinfo \
  -n podinfo --reuse-values --set image.repository=k3d-registry.localhost:5000/podinfo
```

helm-controller reverts that at its next reconcile; the change belongs in
Git.

## 5. Configure

| Kind | Name | File or command |
| --- | --- | --- |
| Images | `podinfo:6.7.0`, `podinfo:6.7.1` | `skopeo copy` |
| ConfigMap, changed | `podinfo/podinfo-values-dev` | `apps/dev/podinfo/values.yaml` |

### 5.1 Mirror

**Change:** copy two podinfo tags from upstream. Pushing images is outside
Kubernetes, so it stays a command. `--all` copies every architecture, so the
digest stays the same as upstream.

```bash
for t in 6.7.0 6.7.1; do
  skopeo copy --all --dest-tls-verify=false \
    docker://ghcr.io/stefanprodan/podinfo:$t \
    docker://localhost:5050/podinfo:$t
done
```

### 5.2 podinfo from the mirror

**Change:** podinfo's dev values name the mirror and pin `6.7.0`. No new
objects; on EKS the same keys would name the ECR repository.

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
      message: k3d
    # ── new ──
    image:
      repository: k3d-registry.localhost:5000/podinfo
      tag: 6.7.0
    # ── end new ──
```

## 6. Deploy

```bash
git add apps/dev/podinfo/values.yaml
git commit -m "podinfo from the local mirror"
git push
flux --context k3d-dev reconcile kustomization apps-dev --with-source
```

## 7. Verify

### The mirror

```bash
skopeo list-tags --tls-verify=false docker://localhost:5050/podinfo
skopeo inspect --format '{{.Digest}}' docker://ghcr.io/stefanprodan/podinfo:6.7.0
skopeo inspect --tls-verify=false --format '{{.Digest}}' docker://localhost:5050/podinfo:6.7.0
```

Expected: both tags listed, and the two digests equal: it's the same image.

### The pods

```bash
kubectl --context k3d-dev -n podinfo get pods -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.containerStatuses[0].imageID}{"\n"}{end}'
```

Expected: each pod's image ID is `k3d-registry.localhost:5000/podinfo@sha256:...`,
the digest it resolved. When a pull fails,
`kubectl --context k3d-dev -n podinfo describe pod` has the reason under
Events.

sofka / k9s: `:pods podinfo`, `d`, the `Image ID` line. sofka extra
([refresher 0](00-tools.md)): `X` names `ErrImagePull` and the event behind it.

## 8. Experiment

Everything here changes `apps/dev/podinfo/values.yaml` and ends where it
started: the mirror, tag `6.7.0`.

Each row is one commit, then its revert. Try any you like.

| Change | Result |
| --- | --- |
| `image.repository: localhost:5050/podinfo` | The new pod is stuck in `ErrImagePull`: inside the cluster, `localhost` is the node. The old pods keep serving, because the rollout never got a new pod ready. |
| `image.tag: 6.7.0@sha256:<digest>`, the digest from `skopeo inspect --tls-verify=false --format '{{.Digest}}' docker://localhost:5050/podinfo:6.7.0` | Works, and can't change whatever happens to the tag. The chart builds `repository:tag`, so the digest goes after the tag. |
| `skopeo copy` without `--all`, to `localhost:5050/podinfo:6.7.0-single`, then compare digests with upstream | They differ: only your architecture was copied, not the manifest list. |

### 8.1 Move a tag under running pods

Full steps: the result surprises, and refresher 9 depends on understanding it.

**Change:** `image.pullPolicy: Always`, so the kubelet resolves the tag to a
digest again on every pod start.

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
      tag: 6.7.0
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
      message: k3d
    image:
      repository: k3d-registry.localhost:5000/podinfo
      tag: 6.7.0
      # ── new ──
      pullPolicy: Always
      # ── end new ──
```

```bash
git add apps/dev/podinfo/values.yaml
git commit -m "podinfo: tag, always pull"
git push
flux --context k3d-dev reconcile kustomization apps-dev --with-source
kubectl --context k3d-dev -n podinfo get pods -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.containerStatuses[0].imageID}{"\n"}{end}'
```

Now push a different image under a tag that already exists: upstream's
`6.7.1`, into the mirror as `6.7.0`. Then restart the pods:

```bash
skopeo copy --all --dest-tls-verify=false \
  docker://ghcr.io/stefanprodan/podinfo:6.7.1 \
  docker://localhost:5050/podinfo:6.7.0
kubectl --context k3d-dev -n podinfo rollout restart deploy podinfo
kubectl --context k3d-dev -n podinfo rollout status deploy podinfo
kubectl --context k3d-dev -n podinfo get pods -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.containerStatuses[0].imageID}{"\n"}{end}'
```

Expected: Git and the pod spec still say `6.7.0`, but the image ID has
changed: the pods run `6.7.1`. Git no longer says what's running. ECR with
tag immutability on refuses that push (`ImageTagAlreadyExistsException`), so
a tag always means one image. On any registry, a digest in the values does
the same (the table above).

Repair the mirror: copy upstream's real `6.7.0` back over the tag, and
restart. This isn't a rollback: Git said `6.7.0` throughout. The upgrade to
`6.7.1` is refresher 9, done by Flux.

```bash
skopeo copy --all --dest-tls-verify=false \
  docker://ghcr.io/stefanprodan/podinfo:6.7.0 \
  docker://localhost:5050/podinfo:6.7.0
kubectl --context k3d-dev -n podinfo rollout restart deploy podinfo
kubectl --context k3d-dev -n podinfo rollout status deploy podinfo
```

`pullPolicy: Always` makes the restart pull it again. Under the default,
`IfNotPresent`, the nodes would keep running the `6.7.1` they cached under
that tag.

**Change:** drop `pullPolicy` again.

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
      tag: 6.7.0
      pullPolicy: Always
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
      message: k3d
    image:
      repository: k3d-registry.localhost:5000/podinfo
      tag: 6.7.0
```

```bash
git add apps/dev/podinfo/values.yaml
git commit -m "podinfo: default pull policy"
git push
flux --context k3d-dev reconcile kustomization apps-dev --with-source
kubectl --context k3d-dev -n podinfo get pods
```

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ErrImagePull` for `localhost:5050/...` | Inside the cluster, `localhost` is the node | Use `k3d-registry.localhost:5000` in anything the cluster reads |
| `curl` from a pod to `k3d-registry.localhost` is refused | curl maps every `*.localhost` name to `127.0.0.1`; containerd and Flux resolve it normally | `wget`, or `curl --resolve` |
| skopeo fails with a TLS error | The registry serves plain HTTP | `--tls-verify=false` (and `--dest-tls-verify=false` when copying to it); `insecure: true` on a Flux ImageRepository |
| Pods run different content under the same tag | No tag immutability: someone overwrote the tag | Mirror a new tag; pin a digest where it matters |
| Mirrored digest differs from upstream | `skopeo copy` without `--all` copied one architecture | Copy with `--all` |

> [!WARNING]
> Semver promotion in [refresher 9](09-image-promotion.md) trusts that tags
> never change, and nothing here enforces it.

## 10. Exercises

1. Mirror an image needed later: `registry.k8s.io/pause:3.10` for refresher 14.
2. Find a multi-arch image's manifest list:
   `skopeo inspect --raw docker://localhost:5050/podinfo:6.7.1 | jq`.
3. Harder: run Zot as a HelmRelease (built-in auth, RBAC, scanning) as a
   second, ECR-like registry. Pods then need an `imagePullSecret`, and
   refresher 9's ImageRepository a `secretRef`.

## 11. Summary

- One registry outside k3d: `localhost:5050` from your machine,
  `k3d-registry.localhost:5000` from the cluster.
- `skopeo copy --all` mirrors an image with its upstream digest.
- A tag can be re-pointed; a digest can't. Without tag immutability, only a
  digest says exactly what runs.
- [Refresher 9](09-image-promotion.md) lets Flux promote new tags from this
  mirror.

**Further reading**

- [k3d registries](https://k3d.io/stable/usage/registries/)
- [skopeo](https://github.com/containers/skopeo)
- [CNCF Distribution](https://distribution.github.io/distribution/)
