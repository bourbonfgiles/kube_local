# 9. Image promotion with Git writeback

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

Image promotion with Git writeback: a new podinfo tag in the registry ends
up committed to this repo and running in the cluster.

**You mirror the image. Everything after that is automated.**

**Why:** Git stays the source of truth. Flux doesn't patch the running
Deployment; it changes the file that describes it, so every release and
every rollback is a commit you can read in `git log`.

![Image promotion workflow: you mirror 6.7.1; ImageRepository lists tags; ImagePolicy picks the newest 6.x; ImageUpdateAutomation commits it to Git; source-controller and kustomize-controller apply the HelmRelease; helm-controller upgrades podinfo](images/09-image-promotion.svg)

## 1. Concepts

### The controllers

Two Flux controllers, installed by refresher 2's `--components-extra`, do steps
2 to 4. The rest are the controllers from [refresher 2](02-flux.md).

| Controller | Kind | Does |
| --- | --- | --- |
| image-reflector-controller | `ImageRepository` | Lists a registry repository's tags on an interval |
| image-reflector-controller | `ImagePolicy` | Picks one tag: newest semver in a range, newest by regex, or alphabetical |
| image-automation-controller | `ImageUpdateAutomation` | Checks out Git, rewrites every field with a marker, commits and pushes |

### How Flux knows which field to change

A **marker** is a YAML comment on the field to rewrite:

**Example only**
```yaml
# apps/base/podinfo/release.yaml
  values:
    image:
      tag: 6.7.0 # {"$imagepolicy": "podinfo:podinfo:tag"}
```

The marker tells image-automation-controller:

- Use the ImagePolicy in namespace `podinfo` named `podinfo`
  (`namespace:name`).
- Write only the tag (the `:tag` suffix), not the full image reference.
- Leave every field without a marker alone.

When the ImagePolicy picks `6.7.1`, the controller rewrites `6.7.0` to
`6.7.1` and commits. That commit is the deployment record.

### Where the tag lives

A marker must be a real comment on a real field, which decides where the
tag can live:

- **Today:** in ConfigMap `podinfo-values-dev`, inside `data.values.yaml`.
  That key is one string, so a marker in it is text, never rewritten.
- **After this refresher:** in HelmRelease `spec.values`, where `image.tag` is
  a field of its own. The ConfigMap keeps the image repository.

helm-controller merges the values in order, and the last one wins:

![helm-controller merges podinfo's values: ConfigMap podinfo-values-base, then ConfigMap podinfo-values-dev (one string field, markers never rewritten), then HelmRelease spec.values with the marked image.tag; the result is k3d-registry.localhost:5000/podinfo:6.7.1](images/09-values-merge.svg)

### Rollback is a policy decision

The ImagePolicy chooses the tag, not a person. To roll back, change its
range and Flux commits the older tag. You'll try each of these in
[Experiment](#8-experiment):

![Which tag each ImagePolicy picks from 6.7.0, 6.7.1 and 6.8.0-rc.1: semver ">=6.0.0 <7.0.0" picks 6.7.1; "6.7.0" picks 6.7.0, a rollback; ">=6.0.0-0" picks 6.8.0-rc.1; alphabetical asc picks 6.8.0-rc.1](images/09-policy-picks.svg)

## 2. On EKS

The same objects pointed at ECR, with an IAM role for
image-reflector-controller to list tags. Promotion between environments is
usually separate clusters reading separate paths or branches, which
[exercises](#10-exercises) 1 to 3 model.

## 3. Prerequisites

![Prerequisites. In the cluster: both image controllers in the FluxInstance (refresher 6); Flux syncing only signed commits, Secret flux-system/git-signers (refresher 6); a deploy key with write access, Secret flux-system/flux-system (refresher 2); podinfo 6.7.0 running from the mirror with 6.7.1 mirrored (refresher 8). On your machine: skopeo, flux, kubectl, git, sofka or k9s](images/09-prerequisites.svg)

From [refresher 2](02-flux.md), [refresher 6](06-flux-operator.md) and
[refresher 8](08-registry.md); tools from [refresher 0](00-tools.md). Check them:

```bash
kubectl --context k3d-dev get deploy -n flux-system image-reflector-controller image-automation-controller
skopeo list-tags --tls-verify=false docker://localhost:5050/podinfo
```

Expected: both Deployments `1/1`, and both `6.7.0` and `6.7.1` listed. The
deploy key's write access is on GitHub: the repo's **Settings**, **Deploy
keys**, **Allow write access** ticked.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Below, Flux does the promoting and commits it.

By hand, a release is someone noticing a new tag and running:

**Example only: don't run it**
```bash
skopeo list-tags --tls-verify=false docker://localhost:5050/podinfo
helm --kube-context k3d-dev upgrade podinfo oci://ghcr.io/stefanprodan/charts/podinfo \
  -n podinfo --reuse-values --set image.tag=6.7.1
```

Git still says `6.7.0`, so helm-controller upgrades the release back at its
next reconcile. Image automation makes the same decision from a policy and
writes it to Git instead.

## 5. Configure

Everything goes in namespace `podinfo`: an ImageUpdateAutomation only uses
ImagePolicies in its own namespace. The image objects go in `apps/dev/`
because they name the k3d registry and this cluster's branch.

| Kind | Name | File | Change |
| --- | --- | --- | --- |
| HelmRelease | `podinfo` | `apps/base/podinfo/release.yaml` | Gains `spec.values.image.tag`, with the marker |
| ConfigMap | `podinfo-values-dev` | `apps/dev/podinfo/values.yaml` | Loses `image.tag` |
| ImageRepository, ImagePolicy, ImageUpdateAutomation | `podinfo` | `apps/dev/podinfo/image.yaml` | New |
| Secret, encrypted | `podinfo/flux-commit-signing` | `secrets/dev/podinfo-flux-commit-signing.yaml` | New: the key Flux signs its commits with |
| Secret | `flux-system/git-signers` | `infrastructure/dev-config/flux/git-signers.yaml` | Adds that key's public half |
| Kustomization | `secrets` | `clusters/dev/secrets.yaml` | Also waits for `apps-base` |
| Alert | `flux-system/discord` | `infrastructure/dev-config/flux/notifications.yaml` | Adds the three image kinds in `podinfo` |

### 5.1 Give the HelmRelease the tag

**Problem:** the marker can't live in the ConfigMap ([where the tag
lives](#where-the-tag-lives)).

**Change:** add `spec.values.image.tag` with the marker.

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
  chartRef:
    kind: OCIRepository
    name: podinfo
  valuesFrom:
    - kind: ConfigMap
      name: podinfo-values-base
    - kind: ConfigMap
      name: podinfo-values-${CLUSTER_NAME}
  # ── new ──
  values:
    image:
      tag: 6.7.0 # {"$imagepolicy": "podinfo:podinfo:tag"}
  # ── end new ──
```

### 5.2 Take the tag out of the ConfigMap

**Problem:** with the tag in both places, `spec.values` wins and the
ConfigMap's copy silently does nothing.

**Change:** delete only the `tag: 6.7.0` line.

> [!WARNING]
> Keep `image.repository`. Without it the chart falls back to its default,
> `ghcr.io/stefanprodan/podinfo`, and podinfo stops pulling from the mirror
> while everything still reports Ready.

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
```

### 5.3 Scan, pick, commit

**Change:** a new file with the three image objects. The ImageRepository
lists the registry's tags, the ImagePolicy picks one, and the
ImageUpdateAutomation writes it over the marker and pushes.

**Write `apps/dev/podinfo/image.yaml`**
```yaml
# apps/dev/podinfo/image.yaml
apiVersion: image.toolkit.fluxcd.io/v1
kind: ImageRepository
metadata:
  name: podinfo
  namespace: podinfo
spec:
  image: k3d-registry.localhost:5000/podinfo
  interval: 1m
  insecure: true
---
apiVersion: image.toolkit.fluxcd.io/v1
kind: ImagePolicy
metadata:
  name: podinfo
  namespace: podinfo
spec:
  imageRepositoryRef:
    name: podinfo
  policy:
    semver:
      range: ">=6.0.0 <7.0.0"
---
apiVersion: image.toolkit.fluxcd.io/v1
kind: ImageUpdateAutomation
metadata:
  name: podinfo
  namespace: podinfo
spec:
  interval: 5m
  sourceRef:
    kind: GitRepository
    name: flux-system
    namespace: flux-system
  git:
    checkout:
      ref:
        branch: master
    commit:
      author:
        name: fluxcdbot
        email: fluxcdbot@users.noreply.github.com
      signingKey:
        type: ssh
        secretRef:
          name: flux-commit-signing
    push:
      branch: master
  update:
    path: ./apps
    strategy: Setters
```

| Field | Why |
| --- | --- |
| ImageRepository `spec.image` | The in-cluster name of the mirror, the same one the pods pull |
| ImageRepository `spec.insecure` | The local registry serves plain HTTP |
| ImageRepository `spec.interval` | How often tags are listed; a new tag waits up to this long |
| ImagePolicy `spec.policy.semver.range` | Any 6.x release; prereleases are excluded |
| ImageUpdateAutomation `spec.sourceRef` | Reuses Flux's own GitRepository, and so its deploy key |
| ImageUpdateAutomation `spec.git.commit.signingKey` | Signs each commit with the SSH key in Secret `flux-commit-signing` (5.4); unsigned, it would stop the sync ([refresher 6](06-flux-operator.md)) |
| ImageUpdateAutomation `spec.git.push.branch` | `master`: Flux commits straight to the branch it syncs |
| ImageUpdateAutomation `spec.update.path` | Only files under `./apps` are searched for markers |

### 5.4 A key for Flux's commits

**Problem:** since [refresher 6](06-flux-operator.md), GitRepository
`flux-system` fetches only commits signed by a key in Secret `git-signers`.
`fluxcdbot`'s commit would be unsigned, and the sync would stop at it.

**Change:** an SSH key for image-automation-controller, made in a folder that
lives in memory and deleted after. The private half goes straight into an
encrypted Secret in `podinfo`, beside the ImageUpdateAutomation, which can
only read Secrets in its own namespace. The public half joins `git-signers`,
rebuilt with the same command as refresher 6, plus one key:

```bash
k=$(mktemp -d "$XDG_RUNTIME_DIR/flux-signing.XXXX")
ssh-keygen -q -t ed25519 -N '' -C fluxcdbot -f "$k/id"
f=secrets/dev/podinfo-flux-commit-signing.yaml
kubectl --context k3d-dev -n podinfo create secret generic flux-commit-signing \
  --from-file=identity="$k/id" --dry-run=client -o yaml \
  | sops --config .sops.yaml encrypt --filename-override "$f" > "$f"
kubectl --context k3d-dev -n flux-system create secret generic git-signers \
  --from-literal=github.asc="$(curl -fsSL https://github.com/web-flow.gpg)" \
  --from-literal=bourbonfgiles.sshpub="$(cut -d' ' -f1,2 ~/.ssh/id_ed25519.pub)" \
  --from-literal=fluxcdbot.sshpub="$(cut -d' ' -f1,2 "$k/id.pub")" \
  --dry-run=client -o yaml > infrastructure/dev-config/flux/git-signers.yaml
rm -r "$k"
grep -c '^sops:' "$f"
```

Expected: `1`. The Secret's key is `identity`, the name
`spec.git.commit.signingKey` with `type: ssh` reads.

**Problem:** Kustomization `secrets` waits only for `infra-base`, but
`podinfo`'s namespace comes from `apps-base`. On a new cluster the Secret
would have nowhere to go, and the whole Kustomization would fail.

**Change:** `secrets` also waits for `apps-base`.

**Replace `clusters/dev/secrets.yaml`**

Before:
```yaml
# clusters/dev/secrets.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: secrets
  namespace: flux-system
spec:
  dependsOn:
    - name: infra-base # creates the namespaces
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./secrets/dev
  prune: true
  decryption:
    provider: sops
    secretRef:
      name: sops-age
```

After:
```yaml
# clusters/dev/secrets.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: secrets
  namespace: flux-system
spec:
  dependsOn:
    - name: infra-base # creates the platform namespaces
    # ── new ──
    - name: apps-base # creates the app namespaces
    # ── end new ──
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./secrets/dev
  prune: true
  decryption:
    provider: sops
    secretRef:
      name: sops-age
```

### 5.5 Send image failures to Discord

**Problem:** the Alert's `eventSources` pair kinds with namespaces, so a
failed scan or a rejected push in `podinfo` would post nothing.

**Change:** three lines, one per image kind.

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
    # ── new ──
    - { kind: ImageRepository, name: "*", namespace: podinfo }
    - { kind: ImagePolicy, name: "*", namespace: podinfo }
    - { kind: ImageUpdateAutomation, name: "*", namespace: podinfo }
    # ── end new ──
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
```

## 6. Deploy

```bash
git add apps/ secrets/ clusters/dev/secrets.yaml infrastructure/dev-config/flux/
git commit -m "Image automation for podinfo"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
flux --context k3d-dev reconcile image update podinfo -n podinfo
git pull
```

| Command | Does |
| --- | --- |
| `git push` | Puts the image objects and the marker on `master` |
| `flux reconcile kustomization flux-system --with-source` | source-controller fetches now, and kustomize-controller applies the new objects, instead of waiting for the interval |
| `flux reconcile image update podinfo` | image-automation-controller runs now instead of within its 5m interval, and pushes its commit |
| `git pull` | Brings `fluxcdbot`'s commit into your clone |

> [!IMPORTANT]
> From now on, `git pull` before every commit: Flux commits to `master` too,
> and your push is rejected until you have its commits.

## 7. Verify

### The image objects

```bash
flux --context k3d-dev get images all -n podinfo
```

Expected: the ImageRepository found both mirrored tags, the ImagePolicy
picked `6.7.1`, and the ImageUpdateAutomation has nothing left to commit:

**Example only: expected output, trimmed**
```text
NAME                     READY  MESSAGE
imagerepository/podinfo  True   successful scan: found 2 tags with checksum sha256:...
imagepolicy/podinfo      True   Latest image tag for k3d-registry.localhost:5000/podinfo resolved to 6.7.1
imageupdateautomation/podinfo  True  repository up-to-date
```

### Flux's commit

```bash
git log -1 --format='%an: %s'
git show --format= HEAD
```

Expected: a commit by `fluxcdbot` changing `tag: 6.7.0` to `tag: 6.7.1` in
`apps/base/podinfo/release.yaml`. A successful push also proves the deploy
key has write access.

Flux accepted its own commit:

```bash
kubectl --context k3d-dev -n flux-system get gitrepository flux-system \
  -o jsonpath='{.status.conditions[?(@.type=="SourceVerified")].message}{"\n"}'
```

Expected: `verified signature of` that commit, with `fluxcdbot`'s key's
fingerprint rather than GitHub's.

### The rollout

```bash
kubectl --context k3d-dev -n podinfo rollout status deploy/podinfo
kubectl --context k3d-dev -n podinfo get deploy podinfo \
  -o jsonpath='{.spec.template.spec.containers[0].image}{"\n"}'
```

Expected: `k3d-registry.localhost:5000/podinfo:6.7.1`. Both the mirror's name
and the new tag matter: see [Troubleshooting](#9-troubleshooting) if the
registry is `ghcr.io`.

sofka / k9s: `:imagerepositories podinfo`, `d` for the tags;
`:imagepolicies podinfo` for the pick. Scan now: sofka `t`; k9s `Shift-r`
(dotfiles plugin). sofka extra ([refresher 0](00-tools.md)): `:rollout-history`
on the Deployment has one revision per Flux commit.

## 8. Experiment

Each row changes the ImagePolicy in `apps/dev/podinfo/image.yaml`: one
commit, then its revert. Flux answers each with its own commit. Try any you
like.

The prerelease rows need a prerelease in the registry first:

**Example only: mirror a prerelease**
```bash
skopeo copy --all --dest-tls-verify=false \
  docker://ghcr.io/stefanprodan/podinfo:6.7.1 \
  docker://localhost:5050/podinfo:6.8.0-rc.1
flux --context k3d-dev reconcile image repository podinfo -n podinfo
```

| `spec.policy` | Result |
| --- | --- |
| `semver.range: "6.7.0"` | `6.7.0`, though `6.7.1` exists: Flux commits the older tag and podinfo rolls back. A rollback is just another policy. |
| `semver.range: ">=6.0.0 <7.0.0"`, with `6.8.0-rc.1` mirrored | Still `6.7.1`: semver ranges skip prereleases. |
| `semver.range: ">=6.0.0-0"` | `6.8.0-rc.1`: the `-0` lets prereleases in. |
| `alphabetical: {order: asc}` | Whichever tag sorts last as a string. That's why semver exists. |

Check each with `flux --context k3d-dev get images policy podinfo -n podinfo`.
End on `">=6.0.0 <7.0.0"`.

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| ImagePolicy picks the new tag, but no commit appears | The marker is missing, mistyped, or not on the same line as the value. There's no error. | Match `namespace:name` to the ImagePolicy exactly, on the `tag:` line |
| No commit, and the marker looks right | The field is outside `spec.update.path`, or inside a ConfigMap's string | Keep the marker under `./apps`, on a real field such as `spec.values` |
| podinfo runs `ghcr.io/stefanprodan/podinfo` | `image.repository` was deleted from `podinfo-values-dev` with the tag | Restore `repository: k3d-registry.localhost:5000/podinfo` ([5.2](#52-take-the-tag-out-of-the-configmap)) |
| Changing the tag in a values ConfigMap does nothing | HelmRelease `spec.values` is merged last and wins | Change the ImagePolicy, not the tag |
| ImageUpdateAutomation not Ready after a scan | The push failed: the deploy key is read-only | Tick **Allow write access** on the deploy key |
| Your `git push` is rejected | `fluxcdbot` committed to `master` since your last pull | `git pull`, then push |
| GitRepository `flux-system` not Ready right after a `fluxcdbot` commit, `SourceVerified` `False` | The commit is unsigned (no `signingKey`), or its key isn't in `git-signers` | Both parts of 5.4; then push a signed commit of your own to move HEAD on |
| ImageUpdateAutomation not Ready: the signing Secret isn't found | Secret `flux-commit-signing` isn't in the automation's namespace | Keep it in `podinfo` |
| A new tag takes minutes to arrive | The ImageRepository scans on its `interval` | `flux --context k3d-dev reconcile image repository podinfo -n podinfo` |
| New content deploys with no commit | The local registry has no tag immutability: overwriting a tag changes what it points at | Mirror a new tag instead of overwriting one |

> [!WARNING]
> The marker is in `apps/base/`, which every cluster shares, so a second
> cluster would get dev's tag. Then move the value out of base: `tag:
> ${podinfo_tag}` in `release.yaml`, `podinfo_tag: 6.7.0 # {"$imagepolicy":
> "podinfo:podinfo:tag"}` under `postBuild.substitute` in each cluster's
> `clusters/<name>/apps.yaml`, and each automation's `update.path` at
> `./clusters/<name>`. A Kustomization patch doesn't work: its marker is
> inside a string again.

## 10. Exercises

1. Two environments: namespaces `podinfo-dev` and `podinfo-prod`, each with
   its own HelmRelease, ImagePolicy and ImageUpdateAutomation. `dev` takes
   prereleases (`>=6.0.0-0`); `prod` only stable. Both namespaces get their
   lines in `notifications.yaml`, as in [5.5](#55-send-image-failures-to-discord),
   and each its own signing Secret, as in [5.4](#54-a-key-for-fluxs-commits).
2. Promote: mirror `6.8.0-rc.1`. Only `dev` moves. Mirror the same image as
   `6.8.0`; `prod` follows.
3. Harder: gate `prod` with review. Set its ImageUpdateAutomation's
   `spec.git.push.branch: flux-image-updates`, so Flux pushes there instead,
   and promotion becomes merging a PR.

## 11. Summary

- image-reflector-controller lists tags (ImageRepository) and picks one
  (ImagePolicy); image-automation-controller writes it to Git
  (ImageUpdateAutomation).
- The tag lives in HelmRelease `spec.values`, on a field with a marker,
  because a ConfigMap's values are one string.
- Every release and rollback is a commit by `fluxcdbot`, signed with its own
  SSH key so the sync accepts it; you only mirror tags and change policies.
- [Refresher 10](10-flagger.md) turns each of these commits into a canary
  release.

**Further reading**

- [Flux guide: automate image updates to Git](https://fluxcd.io/flux/guides/image-update/)
- [ImagePolicy reference](https://fluxcd.io/flux/components/image/imagepolicies/)
- [ImageUpdateAutomation reference](https://fluxcd.io/flux/components/image/imageupdateautomations/)
