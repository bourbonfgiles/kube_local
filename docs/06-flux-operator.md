# 6. Flux Operator, the Web UI and Discord alerts

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

Flux managed by Flux Operator from a FluxInstance in Git, the bootstrap
files gone, the Flux Web UI at `https://flux.kube.internal`, every Flux
failure posted to a Discord channel, and Flux syncing only signed commits.

**Flux upgrades itself from Git, and tells you when anything fails.**

**Why:** upgrading Flux becomes a one-line commit instead of re-running
`flux bootstrap`, the whole estate is visible in one UI, and failures reach
you without looking.

![helm-controller installs Flux Operator, the FluxInstance in Git sets version and components, the operator runs the Flux controllers, and the Web UI is served through Gateway web](images/06-flux-operator.svg)

helm-controller installs the operator, and the operator runs Flux. The loop
is intended: each can repair the other.

## 1. Concepts

### Flux Operator

Refresher 2 installed Flux with `flux bootstrap`: the CLI wrote
`gotk-components.yaml` and `gotk-sync.yaml` into Git, and upgrading means
running it again. **Flux Operator** replaces that: a controller installed
once, which installs, upgrades and repairs the Flux controllers to match a
**FluxInstance**. The same operator serves the **Web UI**: a dashboard of
every Flux object, its dependencies, events and history.

| Kind | What it is |
| --- | --- |
| `FluxInstance` | The Flux install: version, components, cluster settings, and what to sync. One per cluster, named `flux`, in `flux-system` |
| `FluxReport` | Written by the operator: what's installed, its health, and counts of every Flux object. Read it, don't write it |
| `ResourceSet` | Templates a group of objects from inputs. Not used here |

| Without the operator | With it |
| --- | --- |
| `flux bootstrap` writes the controllers into Git | A FluxInstance names a version; the controllers aren't in Git |
| Upgrade: rerun `flux bootstrap` with a newer CLI | Change `spec.distribution.version` and push |
| Add the image controllers: bootstrap again with `--components-extra` | Add them to `spec.components` and push |
| Health: `flux check` | Also the FluxInstance status, the FluxReport and the Web UI |

### The Web UI's access

| Setting in `web.config` | Who gets in | What they can do |
| --- | --- | --- |
| None (this refresher) | Anyone who reaches the page | Read every Flux object, events and logs. Secrets and ConfigMaps hidden |
| `authentication.type: Anonymous` with a group | Anyone, as that one identity | Whatever RBAC grants the group: `flux-web-user` reads everything, Secrets included; `flux-web-admin` adds reconcile, suspend, resume and restarts |
| `authentication.type: OAuth2` (OIDC) | Each person through your identity provider | RBAC per user or group from the IdP |

The chart creates both ClusterRoles. Locally, the default is the safest
choice: read-only, and only your machine can reach the Gateway.

### Alerts to Discord

The UI shows a failure when you look. **notification-controller**, part of
Flux since refresher 2, tells you without looking: every Flux controller sends
it events, and it forwards the ones an Alert selects.

| Kind | Says |
| --- | --- |
| `Provider` | Where to send: `type: discord`, and a Secret holding the webhook URL |
| `Alert` | What to send: which objects (`eventSources`), which severity, to which Provider |
| `Receiver` | The other way: a webhook that triggers a reconcile, such as a GitHub push. Not used here |

![Controller events go to notification-controller, Alert discord keeps the errors, Provider discord sends them with the webhook from SOPS, to your Discord channel](images/06-notifications.svg)

The webhook URL is a credential: anyone who has it can post to the channel.
It goes in Git through SOPS ([refresher 5](05-sops.md)), like the TSIG key.

### Only signed commits

Anyone who can push to `master` changes the cluster. source-controller can
refuse a commit that isn't signed by a key you trust: GitRepository
`spec.verify`. Nothing new is fetched until a trusted commit arrives; what's
already applied stays.

| Term | Means |
| --- | --- |
| `spec.verify.mode: HEAD` | Check the commit `master` points at, the one Flux would apply. `Tag` and `TagAndHEAD` check tags instead |
| `spec.verify.secretRef` | A Secret of public keys: keys ending `.asc` hold PGP keys, `.sshpub` SSH keys |
| GitHub's web-flow key | When you merge a PR, GitHub makes the merge commit and signs it with its own PGP key, so `master`'s HEAD is usually signed by GitHub, not you |
| Condition `SourceVerified` | On the GitRepository: `True` when HEAD's signature matched a key |

The operator writes GitRepository `flux-system`, so the field goes on it as
a FluxInstance `spec.kustomize.patches` entry.

## 2. On EKS

The same chart and the same FluxInstance, which is why it's worth learning
here: it's how Flux is increasingly installed in production. What differs:

| | Here | On EKS |
| --- | --- | --- |
| Web UI access | Default: read-only, no login | `OAuth2` with OIDC (Entra, Okta, Keycloak, Dex), `baseURL` set, IdP groups bound to `flux-web-user` / `flux-web-admin` |
| Exposure | HTTPRoute on Gateway `web`, the private CA's TLS | An internal ALB through the AWS Load Balancer Controller, an ACM certificate |
| Sync source | GitRepository with a deploy key | The same, or an OCI artifact in ECR (`sync.kind: OCIRepository`, `sync.provider: aws`) with no key in the cluster |
| Reaching the UI pod | A CiliumNetworkPolicy for the Gateway (below) | The ALB targets pod IPs from the VPC, so the policy allows the VPC's CIDR instead |
| Alerts | A Discord webhook, its URL in a SOPS Secret | Slack, Teams or PagerDuty; the URL from SOPS with KMS, or External Secrets. `eventMetadata.cluster` tells the clusters apart in one channel |
| Trusted source | GitRepository `spec.verify` on signed commits | The same, plus branch rules requiring signed commits; or an OCI artifact signed with cosign and checked by OCIRepository `spec.verify` |

## 3. Prerequisites

![Prerequisites: the HTTPS Gateway and infra-dev-config (refresher 4), DNS names (refresher 3), SOPS (refresher 5), a Discord webhook URL, commits signed with your SSH key (dotfiles); kubectl, helm, flux, hubble, git, curl, sops, sofka or k9s](images/06-prerequisites.svg)

From [refresher 3](03-external-dns.md), [refresher 4](04-cert-manager.md) and [refresher 5](05-sops.md); tools from [refresher 0](00-tools.md). Check the version Flux runs now. The FluxInstance pins the same minor, so the hand-over isn't also an upgrade:

```bash
flux --context k3d-dev version
```

Expected: the `flux` CLI and every controller on the same minor.

Check git signs your commits with your SSH key (the dotfiles `gitconfig`
sets `gpg.format ssh` and `commit.gpgsign`), and that the same key is on
GitHub under Settings > SSH and GPG keys as a **Signing key**:

```bash
git config --get gpg.format
git log --show-signature -1 --format=%h
```

Expected: `ssh`, then `Good "git" signature` for your email; if HEAD is a
merge GitHub made, a PGP `Good signature` only if you've imported GitHub's
key, otherwise `Can't check signature`. Either is fine.

**In Discord:** a server where you can manage webhooks, and a channel for the
alerts. Server Settings > Integrations > Webhooks > New Webhook, pick the
channel, then Copy Webhook URL. Keep it on the clipboard for step 5.4.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Flux does the same from Git below.

The upstream migration is a `helm install` and a `kubectl apply`:

**Example only: don't run it**
```bash
helm --kube-context k3d-dev upgrade --install flux-operator oci://ghcr.io/controlplaneio-fluxcd/charts/flux-operator --version 0.62.1 \
  -n flux-system -f values-base.yaml -f values-dev.yaml
kubectl --context k3d-dev apply -f instance.yaml
```

Then, once the operator owns everything, delete the bootstrap files from Git.
Each values file becomes a ConfigMap below. `helm show values
oci://ghcr.io/controlplaneio-fluxcd/charts/flux-operator --version 0.62.1`
lists every key.

## 5. Configure and deploy

| Kind | Name | File |
| --- | --- | --- |
| OCIRepository | `flux-system/flux-operator` | `infrastructure/base/flux-operator/source.yaml` |
| HelmRelease | `flux-system/flux-operator` | `infrastructure/base/flux-operator/release.yaml` |
| ConfigMap | `flux-operator-values-base` | `infrastructure/base/flux-operator/values.yaml` |
| ConfigMap | `flux-operator-values-dev` | `infrastructure/dev/flux-operator/values.yaml` |
| HTTPRoute | `flux-system/flux` | `infrastructure/base/flux-operator/route.yaml` |
| CiliumNetworkPolicy | `flux-system/flux-web-from-gateway` | `infrastructure/base/flux-operator/gateway-policy.yaml` |
| FluxInstance | `flux-system/flux` | `infrastructure/dev-config/flux/instance.yaml` |
| Removed | The bootstrap files | `clusters/dev/flux-system/` |
| Secret, encrypted | `flux-system/discord-webhook` | `secrets/dev/flux-discord-webhook.yaml` |
| Provider, Alert | `flux-system/discord` | `infrastructure/dev-config/flux/notifications.yaml` |
| Secret | `flux-system/git-signers` | `infrastructure/dev-config/flux/git-signers.yaml` |
| FluxInstance, changed | `flux-system/flux` | `infrastructure/dev-config/flux/instance.yaml` |

> [!IMPORTANT]
> Five commits, in this order, each checked before the next: the operator
> and the UI, the FluxInstance, the bootstrap files' removal, the Discord
> alerts, then signed commits only.

### 5.1 The operator and the UI

**Change:** the operator's chart, with the Web UI on. It's published as OCI,
so the HelmRelease uses `spec.chartRef` with an OCIRepository, as podinfo's
does.

```bash
mkdir -p infrastructure/base/flux-operator infrastructure/dev/flux-operator
```

**Write `infrastructure/base/flux-operator/source.yaml`**
```yaml
# infrastructure/base/flux-operator/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: OCIRepository
metadata:
  name: flux-operator
  namespace: flux-system
spec:
  interval: 1h
  url: oci://ghcr.io/controlplaneio-fluxcd/charts/flux-operator
  ref:
    tag: 0.62.1
  layerSelector:
    mediaType: application/vnd.cncf.helm.chart.content.v1.tar+gzip
    operation: copy
```

**Write `infrastructure/base/flux-operator/release.yaml`**
```yaml
# infrastructure/base/flux-operator/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: flux-operator
  namespace: flux-system
spec:
  interval: 10m
  chartRef:
    kind: OCIRepository
    name: flux-operator
  valuesFrom:
    - kind: ConfigMap
      name: flux-operator-values-base
    - kind: ConfigMap
      name: flux-operator-values-${CLUSTER_NAME}
```

Every cluster gets the CRDs, the Web UI on port 9080, and its two
ClusterRoles:

**Write `infrastructure/base/flux-operator/values.yaml`**
```yaml
# infrastructure/base/flux-operator/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: flux-operator-values-base
  namespace: flux-system
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    installCRDs: true
    web:
      enabled: true
      rbac:
        createRoles: true
```

This cluster's UI access. Empty means the default, read-only with Secrets
hidden. On EKS this file holds the OIDC settings.

**Write `infrastructure/dev/flux-operator/values.yaml`**
```yaml
# infrastructure/dev/flux-operator/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: flux-operator-values-dev
  namespace: flux-system
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    # No authentication block: anyone who reaches the UI can read, nobody can act.
    web:
      config: {}
```

The HTTPRoute is in base: every cluster has the UI, and the domain is a
variable. The Service is named after the release.

**Write `infrastructure/base/flux-operator/route.yaml`**
```yaml
# infrastructure/base/flux-operator/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: flux
  namespace: flux-system
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: https
  hostnames: ["flux.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: flux-operator
          port: 9080
```

**Problem:** `flux-system` is the one namespace with NetworkPolicies, from
bootstrap: its pods accept traffic only on listed ports, and only from pods.
The chart adds one for port 9080, also from pods. The Gateway isn't a pod:
its traffic to a backend carries Cilium's reserved `ingress` identity, which
a plain NetworkPolicy can't name.

**Change:** a CiliumNetworkPolicy allowing `fromEntities: [ingress]` to port
9080, beside the HTTPRoute it serves.

**Write `infrastructure/base/flux-operator/gateway-policy.yaml`**
```yaml
# infrastructure/base/flux-operator/gateway-policy.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: flux-web-from-gateway
  namespace: flux-system
spec:
  endpointSelector:
    matchLabels:
      app.kubernetes.io/name: flux-operator
  ingress:
    - fromEntities: [ingress]
      toPorts:
        - ports:
            - port: "9080"
              protocol: TCP
```

```bash
git add infrastructure/
git commit -m "Flux Operator and the Web UI"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get helmreleases -n flux-system -w
curl -s -o /dev/null -w '%{http_code}\n' https://flux.kube.internal/
```

Expected: HelmRelease `flux-operator` Ready, then `200`. The operator runs,
but with no FluxInstance it leaves Flux alone. Open
`https://flux.kube.internal` in Zen.

sofka / k9s: `:helmreleases flux-system`

### 5.2 Hand Flux to the operator

**Change:** a FluxInstance saying, as fields, what `flux bootstrap` said in
refresher 2: the same components, repo, branch, path and deploy key Secret, and
the version Flux runs now. Its kind comes from the chart, so it goes in
`infra-dev-config`; it's not in base because the sync path is this
cluster's.

```bash
mkdir -p infrastructure/dev-config/flux
```

**Write `infrastructure/dev-config/flux/instance.yaml`**
```yaml
# infrastructure/dev-config/flux/instance.yaml
apiVersion: fluxcd.controlplane.io/v1
kind: FluxInstance
metadata:
  name: flux
  namespace: flux-system
spec:
  distribution:
    # The minor Flux runs now (`flux version`); bump it in its own commit
    version: "2.9.x"
    registry: ghcr.io/fluxcd
  components:
    - source-controller
    - kustomize-controller
    - helm-controller
    - notification-controller
    - image-reflector-controller
    - image-automation-controller
  cluster:
    type: kubernetes
    multitenant: false
    networkPolicy: true
    domain: cluster.local
  sync:
    kind: GitRepository
    url: ssh://git@github.com/bourbonfgiles/kube_local
    ref: refs/heads/master
    path: clusters/dev
    pullSecret: flux-system
    interval: 1m
```

| Field | Was, in refresher 2 |
| --- | --- |
| `spec.components` | The four defaults plus `--components-extra` |
| `spec.cluster.networkPolicy: true` | The three NetworkPolicies bootstrap created |
| `spec.sync.url`, `ref`, `path` | `--owner`, `--repository`, `--branch`, `--path` |
| `spec.sync.pullSecret` | The deploy key Secret `flux-system` bootstrap made with `--read-write-key` |
| `spec.sync.interval` | The GitRepository's 1m |

```bash
git add infrastructure/dev-config/
git commit -m "Flux managed by Flux Operator"
git push
flux --context k3d-dev reconcile kustomization infra-dev-config --with-source
kubectl --context k3d-dev -n flux-system get fluxinstance flux -w
```

Expected: `READY True`. If `2.9.x` resolves to a newer patch than
`flux version` showed, the controllers roll one by one; Kustomizations carry
on where they were.

sofka / k9s: `:fluxinstances flux-system`, `d`

**The gate for 5.3:** the operator has taken over when Kustomization
`flux-system` no longer owns the controllers:

```bash
flux --context k3d-dev trace -n flux-system deployment kustomize-controller
kubectl --context k3d-dev get fluxreport -n flux-system flux -o yaml
```

Expected: the trace says the Deployment isn't managed by a Flux
Kustomization. If it still names `flux-system`, wait a reconcile and check
again: don't go on until it doesn't.

> [!CAUTION]
> 5.3 deletes the files Kustomization `flux-system` built the controllers
> from. While it still owns them, removing the files means pruning Flux
> itself.

### 5.3 Remove the bootstrap files

**Problem:** the operator now writes GitRepository and Kustomization
`flux-system` itself, so the bootstrap files in Git would fight it.

**Change:** `git rm` the folder.

```bash
git rm -r clusters/dev/flux-system
git commit -m "Remove the flux bootstrap files"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
flux --context k3d-dev check
kubectl --context k3d-dev get kustomizations,helmreleases -A
```

Expected: every Kustomization and HelmRelease Ready, every controller still
running.

### 5.4 Failures to Discord

**Change:** the webhook URL as an encrypted Secret, then a Provider and an
Alert. `read -s` keeps the URL out of shell history and off the screen:

```bash
read -rs 'url?Discord webhook URL: '; echo
f=secrets/dev/flux-discord-webhook.yaml
kubectl --context k3d-dev -n flux-system create secret generic discord-webhook \
  --from-literal=address="$url" --dry-run=client -o yaml \
  | sops --config .sops.yaml encrypt --filename-override "$f" > "$f"
unset url
grep -c '^sops:' "$f"
```

Expected: `1`: it's encrypted. The Discord Provider reads the URL from the
`address` key.

The Provider and Alert are this cluster's: its channel, its name in each
message.

**Write `infrastructure/dev-config/flux/notifications.yaml`**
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

| Field | Why |
| --- | --- |
| Alert `spec.eventSeverity: error` | Only failures; `info` would post every successful reconcile too |
| Alert `spec.eventMetadata.cluster` | Added to every message, so clusters can share a channel |
| Alert `spec.eventSources` | `name: "*"` selects every object of a kind, but only in one namespace, so each namespace with a HelmRelease or chart source gets its own lines |

```bash
git add secrets/ infrastructure/dev-config/
git commit -m "Flux alerts to Discord"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
flux --context k3d-dev get alert-providers -n flux-system
flux --context k3d-dev get alerts -n flux-system
```

Expected: both Ready. Nothing posts until something fails: exercise 1 is the
test.

sofka / k9s: `:providers flux-system`, `:alerts flux-system`

### 5.5 Only signed commits

**Problem:** anyone who can push to `master` deploys, and nothing checks
who made the commit.

**Change:** Secret `git-signers` with the keys you trust, and a FluxInstance
patch adding `spec.verify` to GitRepository `flux-system`. The keys are
public, so the Secret isn't encrypted. Both go in one commit, so the patch
never names a Secret that doesn't exist yet:

```bash
kubectl --context k3d-dev -n flux-system create secret generic git-signers \
  --from-literal=github.asc="$(curl -fsSL https://github.com/web-flow.gpg)" \
  --from-literal=bourbonfgiles.sshpub="$(cut -d' ' -f1,2 ~/.ssh/id_ed25519.pub)" \
  --dry-run=client -o yaml > infrastructure/dev-config/flux/git-signers.yaml
```

| Key | Why |
| --- | --- |
| `github.asc` | GitHub's web-flow key, which signs the merge commits it makes. It holds GitHub's current key and its expired one |
| `bourbonfgiles.sshpub` | Your key, for commits you push to `master` yourself. `cut` drops the key's comment, your email |

**Replace `infrastructure/dev-config/flux/instance.yaml`**

Before:
```yaml
# infrastructure/dev-config/flux/instance.yaml
apiVersion: fluxcd.controlplane.io/v1
kind: FluxInstance
metadata:
  name: flux
  namespace: flux-system
spec:
  distribution:
    # The minor Flux runs now (`flux version`); bump it in its own commit
    version: "2.9.x"
    registry: ghcr.io/fluxcd
  components:
    - source-controller
    - kustomize-controller
    - helm-controller
    - notification-controller
    - image-reflector-controller
    - image-automation-controller
  cluster:
    type: kubernetes
    multitenant: false
    networkPolicy: true
    domain: cluster.local
  sync:
    kind: GitRepository
    url: ssh://git@github.com/bourbonfgiles/kube_local
    ref: refs/heads/master
    path: clusters/dev
    pullSecret: flux-system
    interval: 1m
```

After:
```yaml
# infrastructure/dev-config/flux/instance.yaml
apiVersion: fluxcd.controlplane.io/v1
kind: FluxInstance
metadata:
  name: flux
  namespace: flux-system
spec:
  distribution:
    # The minor Flux runs now (`flux version`); bump it in its own commit
    version: "2.9.x"
    registry: ghcr.io/fluxcd
  components:
    - source-controller
    - kustomize-controller
    - helm-controller
    - notification-controller
    - image-reflector-controller
    - image-automation-controller
  cluster:
    type: kubernetes
    multitenant: false
    networkPolicy: true
    domain: cluster.local
  sync:
    kind: GitRepository
    url: ssh://git@github.com/bourbonfgiles/kube_local
    ref: refs/heads/master
    path: clusters/dev
    pullSecret: flux-system
    interval: 1m
  # ── new ──
  kustomize:
    patches:
      # Fetch only commits signed by a key in Secret git-signers
      - target:
          kind: GitRepository
          name: flux-system
        patch: |
          - op: add
            path: /spec/verify
            value:
              mode: HEAD
              secretRef:
                name: git-signers
  # ── end new ──
```

| Field | Why |
| --- | --- |
| `spec.kustomize.patches[].target` | The object the operator generates from `spec.sync`, which has no `verify` field of its own |
| `patch` | A JSON patch that adds `spec.verify` to it |

```bash
git add infrastructure/dev-config/flux/
git commit -m "Flux syncs only signed commits"
git push
flux --context k3d-dev reconcile kustomization infra-dev-config --with-source
kubectl --context k3d-dev -n flux-system get gitrepository flux-system \
  -o jsonpath='{.status.conditions[?(@.type=="SourceVerified")].message}{"\n"}'
```

**Example only: expected output**
```text
verified signature of
	- commit 'a9faf1f213a32ca61c59cecf13d10d7231a8eb36' with key 'B5690EEEBB952194'
```

The commit is your merge; key `B5690EEEBB952194` is GitHub's web-flow key,
because the PR's merge commit is GitHub's. A commit you push yourself shows
your SSH key's fingerprint instead.

sofka / k9s: `:gitrepositories flux-system`, `d` on `flux-system`

## 6. Verify

Open `https://flux.kube.internal`:

| Look at | Where | Compare with |
| --- | --- | --- |
| Everything not Ready | The front page | `flux --context k3d-dev get all -A --status-selector ready=false`; sofka `ctrl-z` |
| What podinfo depends on | HelmRelease `podinfo`, its graph | sofka `:gitops`; `flux --context k3d-dev trace` |
| What changed, in order | A Kustomization's history | `flux --context k3d-dev events -A` |
| The Flux install itself | The FluxInstance and report | `kubectl --context k3d-dev get fluxreport -n flux-system flux -o yaml` |
| Whose signature HEAD carries | GitRepository `flux-system`, condition `SourceVerified` | `kubectl --context k3d-dev -n flux-system get gitrepository flux-system -o jsonpath='{.status.conditions[?(@.type=="SourceVerified")].message}'` |

The UI is good at the whole estate and what depends on what. sofka stays
faster for one broken thing.

## 7. Experiment

Each row is one commit, then its revert unless it says otherwise. Try any
you like.

| Change | File | Result |
| --- | --- | --- |
| `distribution.version: "2.10.x"` | `infrastructure/dev-config/flux/instance.yaml` | A Flux upgrade as a commit: the operator rolls the controllers to 2.10, and `flux --context k3d-dev version` shows it. Keep this one; your CLI is 2.10 |
| `eventSeverity: info` | `infrastructure/dev-config/flux/notifications.yaml` | Every reconcile that changes something posts too: upgrades, applies, new artifacts. Useful for a deploy log, noisy as an alarm |
| `suspend: true` on the Alert | `infrastructure/dev-config/flux/notifications.yaml` | Silence while breaking things on purpose. Events during it are dropped, not queued |
| Delete `gateway-policy.yaml` | `infrastructure/base/flux-operator/gateway-policy.yaml` | The UI hangs, then `503`. `hubble observe --namespace flux-system --verdict DROPPED` shows `ingress` → `flux-operator` dropped. Put it back |
| Remove `image-automation-controller` from `components` | `infrastructure/dev-config/flux/instance.yaml` | The operator deletes that Deployment within a reconcile. Put it back before refresher 9 |
| An unsigned commit straight to `master`: `git commit --no-gpg-sign --allow-empty -m unsigned`, then `git push`. Only if `master`'s branch rules allow direct pushes | None | GitRepository `flux-system` goes not Ready with `SourceVerified` `False`, Discord gets the error, and every Kustomization stays on the last verified commit. Recover with a signed one: `git commit --allow-empty -m signed`, then `git push` |
| `web.config` with `authentication.type: Anonymous`, `anonymous.groups: [flux-web-admins]`, plus a ClusterRoleBinding of `flux-web-admins` to `flux-web-admin` | `infrastructure/dev/flux-operator/values.yaml`, a new file beside it | Reconcile, suspend and resume buttons appear for everyone who reaches the page. Bound to `flux-web-user` instead, it can read Secrets, which the default can't |

## 8. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| The UI hangs, or returns `503` | The `flux-system` NetworkPolicies drop the Gateway's traffic, which isn't from a pod | Keep `gateway-policy.yaml`. `hubble observe --namespace flux-system --verdict DROPPED --last 20` shows the drop; run `cilium --context k3d-dev hubble port-forward` first if `hubble` can't connect |
| Flux's controllers disappear after 5.3 | The bootstrap files were removed before the operator owned the controllers | The `flux trace` gate in 5.2 |
| Controllers roll back to an older version | `distribution.version` is older than what runs: a downgrade | Match the running minor first; upgrade as its own commit |
| helm-controller is broken, so it can't fix the operator | The loop: helm-controller installs the operator, the operator runs helm-controller | Upgrade the operator with the **Example only** `helm` command in section 4; the HelmRelease adopts the release again afterwards |
| A failure posts nothing | Its namespace isn't in the Alert's `eventSources`: `*` doesn't cross namespaces | Each later refresher adds its namespaces; podinfo's lines go in refresher 10 |
| Something is stuck but nothing posts | Errors only: a `dependsOn` that's never met isn't a failure | Check the UI or `flux --context k3d-dev get all -A --status-selector ready=false` |
| Silence, and Flux is down | If Flux or notification-controller is down, nothing posts | Watch Flux from outside it: [refresher 7](07-monitoring.md)'s Alertmanager can |
| GitRepository `flux-system` not Ready, `SourceVerified` `False` | HEAD is unsigned, or signed by a key not in `git-signers`: another machine's, or a new GitHub key | Push a commit signed by a listed key. For a new key, add it to `git-signers.yaml` and merge that from a PR, so GitHub signs it |
| On a new cluster, GitRepository `flux-system` never becomes Ready | The FluxInstance asks for `git-signers`, which only Flux itself would apply | Apply the Secret by hand before the FluxInstance (below) |

> [!NOTE]
> A rebuild no longer uses `flux bootstrap`. The deploy key Secret is the
> one piece made by hand: `flux create secret git` generates a key and prints
> the public half to add to GitHub with write access. Then the operator and
> the FluxInstance:
>
> **Example only: after a rebuild**
> ```bash
> flux --context k3d-dev create secret git flux-system -n flux-system \
>   --url=ssh://git@github.com/bourbonfgiles/kube_local
> helm --kube-context k3d-dev install flux-operator oci://ghcr.io/controlplaneio-fluxcd/charts/flux-operator \
>   --version 0.62.1 -n flux-system
> kubectl --context k3d-dev apply -f infrastructure/dev-config/flux/git-signers.yaml
> kubectl --context k3d-dev apply -f infrastructure/dev-config/flux/instance.yaml
> ```
>
> Secret `sops-age` went with the old cluster too, so Kustomization
> `secrets` fails until you make a new key, put its public half in
> `.sops.yaml` and run `sops updatekeys` on every file under `secrets/`:
> [refresher 5](05-sops.md), steps 5.2 and 5.3, then exercise 2.

## 9. Exercises

1. Break podinfo's chart: set `ref.tag` in `apps/base/podinfo/source.yaml`
   to a tag that doesn't exist and push. Discord gets the OCIRepository
   error with `cluster: dev`; find the same failure in the UI, then sofka.
   Revert.
2. Write down how this cluster now comes back after `kube-delete` /
   `kube-create`: no `flux bootstrap`, so what creates the deploy key Secret,
   `git-signers`, the operator and the FluxInstance, in what order? Compare with the
   **Example only** under Troubleshooting.
3. Rotate the webhook: delete it in Discord, make a new one, and rerun 5.4's
   first block with the new URL. It overwrites the encrypted file. Push,
   then break something to prove the new one works and the old one doesn't.
4. Commit from a second machine, such as a Mac with its own key. Add its
   public key to `git-signers` as another `.sshpub` entry, merge that from a
   PR, then push a signed commit from it and read `SourceVerified`.
5. Harder: with the Anonymous admin row applied, suspend `podinfo` from the
   UI. Find in `kubectl --context k3d-dev get helmrelease podinfo -n podinfo
   -o yaml` what that did, and why Flux doesn't undo it from Git.

## 10. Coming from Argo CD

| Argo CD | Flux with the operator |
| --- | --- |
| Argo CD Operator and the `ArgoCD` resource | Flux Operator and the `FluxInstance` |
| The Argo CD UI | The Flux Web UI |
| App tree view | A HelmRelease or Kustomization's dependency graph |
| Sync and refresh buttons | Reconcile; behind RBAC (`flux-web-admin`) |
| Projects and RBAC in `argocd-rbac-cm` | Kubernetes RBAC: the UI acts as the signed-in user, or the anonymous identity |
| Dex built in for SSO | OIDC to any provider; Dex only if you run it |
| GnuPG keys and an AppProject's `signatureKeys` | GitRepository `spec.verify`, with PGP or SSH keys in a Secret |

How they differ: the Argo CD UI is also where you create and edit
applications. The Flux UI only shows and nudges: every change is still a
commit.

## 11. Summary

- A FluxInstance in `infra-dev-config` replaces the bootstrap files; Flux
  upgrades are a `distribution.version` commit.
- The Web UI at `flux.kube.internal` is read-only, behind a
  CiliumNetworkPolicy for the Gateway.
- A Provider and an Alert post every Flux error to Discord, per namespace.
- GitRepository `flux-system` fetches only commits signed by GitHub's merge
  key or yours, listed in Secret `git-signers`.
- [Refresher 7](07-monitoring.md) adds Prometheus and Grafana.

**Further reading**

- [Flux Web UI](https://fluxoperator.dev/web-ui/)
- [Migrating from bootstrap to Flux Operator](https://fluxoperator.dev/docs/guides/migration/)
- [FluxInstance controllers](https://fluxoperator.dev/docs/instance/controllers/)
- [Web UI user management](https://fluxoperator.dev/docs/web-ui/user-management/)
- [Web UI config API](https://fluxoperator.dev/docs/web-ui/web-config-api/)
- [Discord Provider](https://fluxcd.io/flux/components/notification/providers/#discord)
- [Alert reference](https://fluxcd.io/flux/components/notification/alerts/)
- [GitRepository commit verification](https://fluxcd.io/flux/components/source/gitrepositories/#verification)
- [GitHub: commit signature verification](https://docs.github.com/en/authentication/managing-commit-signature-verification/about-commit-signature-verification)
