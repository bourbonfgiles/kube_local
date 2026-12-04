# 0. kubectl, sofka and k9s

## What we're building

One way to look at anything in these lessons from three tools, and a habit
for working out **why** something is broken before reading its YAML.

**Why:** every later lesson checks its work with these tools. Each check is
the `kubectl` command, then one `sofka / k9s:` line with the keys, so they
need to be familiar first.

```mermaid
flowchart LR
  kubectl["kubectl<br/>one request, then exit"] --> api["API server<br/>k3d-dev"]
  sofka["sofka<br/>watches; Flux and Helm<br/>through the API directly"] --> api
  k9s["k9s<br/>watches; Flux via plugins<br/>that run the flux CLI"] --> api
```

## 1. Concepts

All three are clients of the same API server. None of them installs anything
in the cluster.

| Tool | What it is | Best at |
| --- | --- | --- |
| `kubectl` | The reference CLI | Anything scriptable or copy-pasteable, and the exact command a doc or an error message gives you |
| sofka | A TUI over watches, in Rust, inspired by k9s | The default: browsing and acting, and working out *why* with Explain, Timeline, Diff, and Flux and Helm built in |
| k9s | The established TUI, in Go | The fallback where sofka isn't installed, with the dotfiles aliases and Flux plugins |

sofka and k9s share most keys and the `:` command syntax, so `:pods podinfo`,
`d`, `l`, `s`, `y`, `x` and `Shift-f` do the same thing in both.

### Which tool when

| You want to | Reach for |
| --- | --- |
| Watch something come up, tail logs, shell in, port-forward | sofka or k9s |
| Know why a pod, Deployment or HelmRelease is unhealthy | sofka `X` |
| Know what changed and when, while you were watching | sofka `T`, `:diff` |
| Reconcile, suspend or resume a Flux object | sofka `t`, k9s `Shift-r` / `Shift-t` (dotfiles plugins), or `flux` |
| Put a check in a script, a README or a commit message | `kubectl` |
| Diff, trace or bootstrap Flux | `flux` |

## 2. On EKS

The same three tools. Both TUIs use the kubeconfig's exec plugin
(`aws eks get-token`), and sofka prompts for MFA if the plugin asks. Start
either with `--readonly` against a shared cluster.

## 3. Prerequisites

**In the cluster:** nothing. metrics-server (k3s ships it) adds CPU and
memory columns to both TUIs.

**On your machine:** `kubectl`, `sofka` and `k9s` from the dotfiles
brewfile. This page was written against sofka 0.32.0 and k9s 0.51.0:

```bash
sofka --version
k9s version --short
```

## 4. Start the tools

Launch the TUIs bare and pick the cluster inside them. Everything after that
is a `:` command in the app.

| | kubectl | sofka | k9s |
| --- | --- | --- | --- |
| Pick the cluster | `--context k3d-dev` on every command | `:ctx`, `⏎` on `k3d-dev` | `:ctx`, `⏎` on `k3d-dev` |
| Open a view in a namespace | `-n podinfo` | `:pods podinfo` | `:pods podinfo` |
| Open a view in all namespaces | `kubectl --context k3d-dev get helmreleases -A` | `:helmreleases all` | `:helmreleases all` |
| Change namespace, keep the view | | `:ns flux-system` | `:ns`, `⏎` on one |
| No writes | n/a | `sofka --readonly` | `k9s --readonly` |
| Check the connection | `kubectl --context k3d-dev cluster-info` | `sofka --context k3d-dev --check` | |

> [!WARNING]
> Inside the app there are no flags: `:kustomizations -A` looks for a namespace
> called `-A` and shows nothing. Use `all` (or `*`).

### Bring the k9s setup across (optional)

sofka can import the k9s config. Look before writing anything:

```bash
sofka import k9s --dry-run
```

It reads the k9s config and writes into `~/.config/sofka`, outside chezmoi.
sofka's Flux actions are built in, so the plugins aren't needed.

## 5. Side by side

| Do, on lesson 2's podinfo | kubectl | sofka | k9s |
| --- | --- | --- | --- |
| List | `kubectl --context k3d-dev get pods -n podinfo` | `:pods podinfo` | `:pods podinfo` |
| All namespaces | `-A` | `0` | `0` |
| Switch namespace | `-n flux-system` | `n` | `:ns`, then `⏎` |
| Custom resources | `kubectl --context k3d-dev get crds` | `:crds`, `⏎` on one | `:crds`, `⏎` on one |
| Describe | `kubectl --context k3d-dev -n podinfo describe deploy podinfo` | `d` | `d` |
| YAML | `kubectl --context k3d-dev -n podinfo get deploy podinfo -o yaml` | `y` | `y` |
| Events for an object | `kubectl --context k3d-dev -n podinfo events --for deploy/podinfo` | `E` | `:events`, filter |
| Logs, follow | `kubectl --context k3d-dev -n podinfo logs -f deploy/podinfo` | `l` | `l` |
| Previous container's logs | `kubectl --context k3d-dev -n podinfo logs -p deploy/podinfo` | `p` | `p` |
| Shell | `kubectl --context k3d-dev -n podinfo exec -it deploy/podinfo -- sh` | `s` | `s` |
| Port-forward | `kubectl --context k3d-dev -n podinfo port-forward svc/podinfo 9898` | `f` or `Shift-f`, `:pf` to manage | `Shift-f`, `:pf` to manage |
| Decode a Secret | `kubectl --context k3d-dev -n flux-system get secret flux-system -o jsonpath='{.data.identity\.pub}' \| base64 -d` | `x` | `x` |
| Owner | `kubectl --context k3d-dev -n podinfo get pods -l app.kubernetes.io/name=podinfo -o jsonpath='{.items[*].metadata.ownerReferences[*].name}'` | `Shift-j` | `Shift-j` |
| Restart a workload | `kubectl --context k3d-dev -n podinfo rollout restart deploy/podinfo` | `r` | `r` |
| Only what's broken | | `ctrl-z` | `ctrl-z` |
| Tree from a kind down to containers | | `:deploy podinfo`, then `:xray` | `:xray deploy podinfo` |
| Helm releases | `helm --kube-context k3d-dev list -A` | `:helm`, `⏎` for history | `:helm`, `r` for history |
| Flux reconcile | `flux --context k3d-dev reconcile hr podinfo -n podinfo` | `t` | `Shift-r` (plugin) |
| Flux suspend | `flux --context k3d-dev suspend hr podinfo -n podinfo` | `t` | `Shift-t` (plugin) |
| Flux resume | `flux --context k3d-dev resume hr podinfo -n podinfo` | `t` | `Shift-t` (plugin) |
| Where an object came from | `flux --context k3d-dev trace -n podinfo deployment podinfo` | `:gitops` | `Shift-q` (plugin) |

Both TUIs list every key for the current view with `?`.

## 6. Diagnose with sofka

k9s shows the state; sofka also reads it for you. The loop:

```mermaid
flowchart LR
  faults["ctrl-z<br/>only what's broken"] --> x["X<br/>why"]
  x -->|"⏎ on a finding"| ev["the pod, E events, l logs"]
  x --> t["T<br/>what changed, and when"]
  t --> diff[":diff<br/>the change itself"]
  x -->|"Flux-managed?"| gitops[":gitops<br/>Kustomization, HelmRelease, source"]
```

| Key / command | Answers | Notes |
| --- | --- | --- |
| `ctrl-z` | What needs attention here? | Pods not ready, workloads not `Ready`, failed Jobs, Flux objects suspended or not `Ready` |
| `X` / `:explain` | Why is this unhealthy? | Workloads: rollout state, blocking pods and their reason (`ImagePullBackOff`, `CrashLoopBackOff`, `OOMKilled`, unschedulable, failed probes). Jobs, CronJobs, PVCs and Nodes get their own checks. Any other kind: its `Ready` condition and the other conditions. Recent Warning events for all. `⏎`, `E` or `l` on a finding jumps to it. |
| `T` / `:timeline` | What changed, in order? | Replica, readiness, phase, restart and condition changes. Only what sofka saw while it ran; nothing on disk. |
| `:diff` | What exactly changed? | Against `last-applied-configuration`, or for Flux- and Helm-managed objects, the previous version this session saw |
| `:gitops` | Who owns this? | Highlight the object first; with nothing selected it opens empty. The Kustomization or HelmRelease, its source with applied and latest revision, `dependsOn`, and the managed resources. sofka's `flux trace`. |
| `⏎` on a HelmRelease, or `:helm` | What did Helm actually install? | Revision history; `⏎` values, `y` manifest, `d` notes. Read from Helm's own Secrets. |
| `u` / `:adjacent` | What's connected to this? | Owners, children, and the ConfigMaps, Secrets, claims and node it names, one hop each way |
| `:rollout-history` | Which revision broke it? | Deployment, StatefulSet and DaemonSet revisions; `⏎` diffs one against live |
| `:bundle` | Hand it to someone | YAML, owner, Explain, events, timeline and recent logs as one redacted Markdown file (`:bundle-save`) |
| `ctrl-z` in logs | Only the errors | Warning and error lines, when the app's log format says which they are |

> [!TIP]
> Leave sofka open on the namespace before breaking something. Timeline and
> the session diff only know what they watched.

## 7. Experiment: three failures at once

### 7.1 Break three Deployments

**Problem:** three Deployments, each failing differently: an image tag that
doesn't exist, a container that exits, and a CPU request no node can meet.

**Write `~/repos/personal/scratch/00/broken.yaml`**
```yaml
# ~/repos/personal/scratch/00/broken.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: broken
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: bad-tag
  namespace: broken
spec:
  selector: {matchLabels: {app: bad-tag}}
  template:
    metadata: {labels: {app: bad-tag}}
    spec:
      containers:
        - name: podinfo
          image: ghcr.io/stefanprodan/podinfo:0.0.0-nope
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: crashloop
  namespace: broken
spec:
  selector: {matchLabels: {app: crashloop}}
  template:
    metadata: {labels: {app: crashloop}}
    spec:
      containers:
        - name: busybox
          image: busybox:1.37
          command: [sh, -c, "echo starting; sleep 2; echo oh no >&2; exit 1"]
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: too-big
  namespace: broken
spec:
  selector: {matchLabels: {app: too-big}}
  template:
    metadata: {labels: {app: too-big}}
    spec:
      containers:
        - name: podinfo
          image: ghcr.io/stefanprodan/podinfo:6.7.1
          resources:
            requests: {cpu: "64"}
```

Open sofka on the namespace first, so its timeline records every event:
`:deployments broken`. Then, in a second terminal:

```bash
kubectl --context k3d-dev apply -f ~/repos/personal/scratch/00/broken.yaml
```

### 7.2 Find out why

| Try | kubectl | sofka | k9s |
| --- | --- | --- | --- |
| Find what's broken | `kubectl --context k3d-dev get pods -n broken` | `ctrl-z` | `:pods broken`, `ctrl-z` |
| `bad-tag`: why | `kubectl --context k3d-dev -n broken describe pod -l app=bad-tag`, read Events | `X` on the Deployment | `d` on the pod |
| `crashloop`: what it said | `kubectl --context k3d-dev -n broken logs -p -l app=crashloop` | `X`, then `l` on the finding | `p` on the pod |
| `too-big`: why | `kubectl --context k3d-dev get events -n broken --field-selector reason=FailedScheduling` | `X`: unschedulable, and the scheduler's message | `:events broken` |
| What happened, in order | `kubectl --context k3d-dev get events -n broken --sort-by=.lastTimestamp` | `T` on `crashloop`: each restart | `:events broken` |

Expected: `bad-tag` in `ImagePullBackOff`, `crashloop` in `CrashLoopBackOff`
with `oh no` in its previous logs, and `too-big` Pending with a
`FailedScheduling` event for insufficient CPU.

### 7.3 Fix `bad-tag` and watch the rollout

**Change:** `bad-tag`'s image to `6.7.1`.

**Replace `~/repos/personal/scratch/00/broken.yaml`**

Before:
```yaml
# ~/repos/personal/scratch/00/broken.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: broken
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: bad-tag
  namespace: broken
spec:
  selector: {matchLabels: {app: bad-tag}}
  template:
    metadata: {labels: {app: bad-tag}}
    spec:
      containers:
        - name: podinfo
          image: ghcr.io/stefanprodan/podinfo:0.0.0-nope
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: crashloop
  namespace: broken
spec:
  selector: {matchLabels: {app: crashloop}}
  template:
    metadata: {labels: {app: crashloop}}
    spec:
      containers:
        - name: busybox
          image: busybox:1.37
          command: [sh, -c, "echo starting; sleep 2; echo oh no >&2; exit 1"]
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: too-big
  namespace: broken
spec:
  selector: {matchLabels: {app: too-big}}
  template:
    metadata: {labels: {app: too-big}}
    spec:
      containers:
        - name: podinfo
          image: ghcr.io/stefanprodan/podinfo:6.7.1
          resources:
            requests: {cpu: "64"}
```

After:
```yaml
# ~/repos/personal/scratch/00/broken.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: broken
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: bad-tag
  namespace: broken
spec:
  selector: {matchLabels: {app: bad-tag}}
  template:
    metadata: {labels: {app: bad-tag}}
    spec:
      containers:
        - name: podinfo
          # ── new ──
          image: ghcr.io/stefanprodan/podinfo:6.7.1
          # ── end new ──
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: crashloop
  namespace: broken
spec:
  selector: {matchLabels: {app: crashloop}}
  template:
    metadata: {labels: {app: crashloop}}
    spec:
      containers:
        - name: busybox
          image: busybox:1.37
          command: [sh, -c, "echo starting; sleep 2; echo oh no >&2; exit 1"]
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: too-big
  namespace: broken
spec:
  selector: {matchLabels: {app: too-big}}
  template:
    metadata: {labels: {app: too-big}}
    spec:
      containers:
        - name: podinfo
          image: ghcr.io/stefanprodan/podinfo:6.7.1
          resources:
            requests: {cpu: "64"}
```

```bash
kubectl --context k3d-dev apply -f ~/repos/personal/scratch/00/broken.yaml
kubectl --context k3d-dev -n broken rollout status deploy/bad-tag
kubectl --context k3d-dev -n broken rollout history deploy/bad-tag
```

Expected: two revisions. sofka: `:rollout-history` on the Deployment, `⏎` on
revision 1 for the old image line. k9s: `z` on the Deployment for its
ReplicaSets.

### 7.4 Clean up

```bash
kubectl --context k3d-dev delete -f ~/repos/personal/scratch/00/broken.yaml
```

## 8. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `:kustomizations -A` shows nothing | Inside the TUIs `-A` is read as a namespace name | `:kustomizations all` |
| `d` tells you little | `d` is `kubectl describe`: only as good as the object's status and events | Read the controller's logs, or `y` for the full status |
| `X` says little about an HTTPRoute | Explain reads `Ready` and other conditions; an HTTPRoute keeps status per parent Gateway | `d` on the HTTPRoute |
| Timeline and `:diff` are empty | They start empty every time sofka starts | Open sofka before making the change |
| A reconcile, suspend or edit is undone | The object is managed from Git: sofka's `t` patches it directly, k9s's plugins run `flux` | Change it in Git; sofka warns before editing one |
| `Shift-r` does nothing in k9s | The key comes from the dotfiles k9s plugins, scoped to certain Flux kinds | Use it on a Flux kind, or `flux --context k3d-dev reconcile ...` |

## 9. Coming from Argo CD

sofka drives Argo CD the same way it drives Flux, without the `argocd` CLI:
`t` on an Application syncs, refreshes, suspends or resumes, and `⏎` (or
`:argocd`) opens its sources, revisions, managed objects and what's blocking
it. That's for work clusters; nothing here runs Argo CD.

## 10. Summary

- `kubectl` for anything scripted or quoted; sofka to browse and diagnose;
  k9s where sofka isn't installed.
- The diagnosis loop: `ctrl-z`, `X`, `T`, `:diff`, `:gitops`.
- [Lesson 1](01-cilium.md) uses these on Cilium and the first Gateway.

**Further reading**

- [sofka](https://sofka.rs)
- [sofka key reference, v0.32.0](https://github.com/nklmilojevic/sofka/blob/v0.32.0/docs/keys.md)
- [sofka debugging guide, v0.32.0](https://github.com/nklmilojevic/sofka/blob/v0.32.0/docs/debugging.md)
- [k9s commands](https://k9scli.io/topics/commands/)
- [kubectl quick reference](https://kubernetes.io/docs/reference/kubectl/quick-reference/)
