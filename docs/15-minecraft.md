# 15. Minecraft (Java)

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

A Minecraft server you and friends can join, and a flame graph of what its
JVM spends time on, taken with BPF from the host.

**The JVM in the pod is a process on your machine, so BPF tools profile it directly.**

**Why:** a real stateful JVM workload, with players to make load, for the
BPF Performance Tools book. Rootful Podman shares the host's PID view, so
the JVM is an ordinary process to tools on your machine.

![A Minecraft client on your LAN reaches host port 25565, k3d maps it to NodePort 30000 and Service minecraft, the JVM in the pod; BCC and bpftrace profile it from the host](images/15-minecraft.svg)

## 1. Concepts

The `itzg/minecraft-server` image downloads and runs the server jar; its
Helm chart adds the Service, a PersistentVolumeClaim for the world, and an
RCON side door for console commands.

| Piece | What |
| --- | --- |
| Deployment, one replica | One server process, `java ... minecraft_server` |
| PersistentVolumeClaim | The world, on k3s `local-path` storage on one node |
| Service | Port 25565. Here a NodePort, because k3d maps host 25565 to node port 30000 |
| RCON | Remote console on a second port, used by `rcon-cli` inside the pod |

## 2. On EKS

Nothing Minecraft-specific. The same chart would use a `LoadBalancer`
Service (an NLB) and an EBS volume. The profiling technique applies to any
JVM service.

## 3. Prerequisites

![Prerequisites: Flux (refresher 2), about 3 GB of spare memory, host port 25565 mapped by dotfiles; kubectl, helm, flux, git, sofka or k9s, bpftrace, BCC tools and a Minecraft Java client](images/15-prerequisites.svg)

From [refresher 2](02-flux.md) and the dotfiles k3d config; tools from [refresher 0](00-tools.md). `bpftrace` and the BCC tools in `/usr/share/bcc/tools/` are built into the os_build image. Check the memory:

```bash
kubectl --context k3d-dev top nodes
```

Expected: about 3 GB free across the workers.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Flux does the same from Git below.

**Example only: don't run it**
```bash
helm --kube-context k3d-dev upgrade --install minecraft minecraft \
  --repo https://itzg.github.io/minecraft-server-charts/ --version 5.2.0 \
  -n minecraft --create-namespace -f values-base.yaml -f values-dev.yaml
```

## 5. Configure

| Kind | Name | File |
| --- | --- | --- |
| Namespace | `minecraft` | `apps/base/minecraft/namespace.yaml` |
| HelmRepository | `itzg` | `apps/base/minecraft/source.yaml` |
| HelmRelease | `minecraft` | `apps/base/minecraft/release.yaml` |
| ConfigMap | `minecraft-values-base` | `apps/base/minecraft/values.yaml` |
| ConfigMap | `minecraft-values-dev` | `apps/dev/minecraft/values.yaml` |
| Alert, changed | `flux-system/discord` | `infrastructure/dev-config/flux/notifications.yaml`: adds `minecraft` |

### 5.1 The chart

**Change:** the chart, its source and its release.

```bash
mkdir -p apps/base/minecraft apps/dev/minecraft
```

**Write `apps/base/minecraft/namespace.yaml`**
```yaml
# apps/base/minecraft/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: minecraft
```

**Write `apps/base/minecraft/source.yaml`**
```yaml
# apps/base/minecraft/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: itzg
  namespace: minecraft
spec:
  interval: 1h
  url: https://itzg.github.io/minecraft-server-charts/
```

**Write `apps/base/minecraft/release.yaml`**
```yaml
# apps/base/minecraft/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: minecraft
  namespace: minecraft
spec:
  interval: 10m
  chart:
    spec:
      chart: minecraft
      version: 5.2.0
      sourceRef:
        kind: HelmRepository
        name: itzg
  valuesFrom:
    - kind: ConfigMap
      name: minecraft-values-base
    - kind: ConfigMap
      name: minecraft-values-${CLUSTER_NAME}
```

### 5.2 Server, memory and storage

**Change:** base values for the server, the JVM and the world's volume.

**Write `apps/base/minecraft/values.yaml`**
```yaml
# apps/base/minecraft/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: minecraft-values-base
  namespace: minecraft
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    minecraftServer:
      eula: "TRUE"          # you accept the Minecraft EULA
      type: VANILLA
      version: "26.3"
      memory: 2048M
      jvmXXOpts: "-XX:+PreserveFramePointer"   # keeps stacks walkable for BPF
    resources:
      requests: {cpu: 500m, memory: 2560Mi}
      limits: {memory: 3Gi}
    persistence:
      dataDir:
        enabled: true
        Size: 5Gi           # capital S in this chart
```

| Value | Why |
| --- | --- |
| `minecraftServer.memory` | The JVM heap. Heap plus JVM overhead must fit under `resources.limits.memory` |
| `minecraftServer.jvmXXOpts` | Frame pointers, so BPF tools can walk Java stacks |
| `persistence.dataDir` | A PersistentVolumeClaim for the world |

### 5.3 The NodePort

**Change:** dev values for a NodePort on 30000. It's dev-only because the
port mapping is k3d's.

**Write `apps/dev/minecraft/values.yaml`**
```yaml
# apps/dev/minecraft/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: minecraft-values-dev
  namespace: minecraft
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    minecraftServer:
      serviceType: NodePort
      nodePort: 30000
```

### 5.4 Failures in `minecraft` to Discord

**Change:** two lines in the Alert.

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
    # ── new ──
    - { kind: HelmRelease, name: "*", namespace: minecraft }
    - { kind: HelmRepository, name: "*", namespace: minecraft }
    # ── end new ──
```

## 6. Deploy

```bash
git pull
git add apps/ infrastructure/dev-config/flux/notifications.yaml
git commit -m "Minecraft"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev -n minecraft logs deploy/minecraft -f
```

The first start downloads the server jar, so pods need working external
DNS.

## 7. Verify

Expected: the log ends with `Done`. Then join from a client at this
machine's LAN address, port 25565.

sofka / k9s: `:pods minecraft`, `l`.

The console:

```bash
kubectl --context k3d-dev -n minecraft exec -it deploy/minecraft -- rcon-cli list
kubectl --context k3d-dev -n minecraft exec -it deploy/minecraft -- rcon-cli tps
```

Expected: the players online, and ticks per second near 20.

sofka / k9s: `s` on the pod, then `rcon-cli list` and `rcon-cli tps`.

Memory against the limit, and the world on its PVC:

```bash
kubectl --context k3d-dev -n minecraft top pod
kubectl --context k3d-dev get pvc -n minecraft
```

sofka / k9s: `d` on the pod for `OOMKilled`; `:pvc minecraft`. They differ
on memory:

| sofka | k9s |
| --- | --- |
| `⏎` on the pod shows memory as a share of request and limit, with a five-minute trend; `X` says `OOMKilled`; `x` on the PVC browses its files through the server pod ([refresher 0](00-tools.md)) | The `%MEM/L` column in `:pods minecraft` |

## 8. Experiment

Each row is one commit to `apps/base/minecraft/values.yaml`, then its
revert. Try any you like.

| Change | Result |
| --- | --- |
| Heap `memory: 1024M` (from `2048M`) | Faster startup, lower `tps` with players on |
| `resources.limits: {memory: 2304Mi}` (from `3Gi`) | OOM killed under load: `describe pods` shows `OOMKilled` under `Last State`. Profiling step 8.3.6 watches the same kill from the kernel's side |

### 8.1 Prune the release, then bring it back

Full steps: whether the world survives surprises people.

**Change:** take the HelmRelease out of Git and put it back, leaving the
namespace.

```bash
git pull
git rm apps/base/minecraft/release.yaml
git commit -m "Minecraft: drop the release"
git push
flux --context k3d-dev reconcile kustomization apps-base --with-source
kubectl --context k3d-dev get pvc,pv -A | grep minecraft
git pull
git revert --no-edit -m 1 HEAD   # HEAD is the PR's merge commit
git push
flux --context k3d-dev reconcile kustomization apps-base --with-source
kubectl --context k3d-dev get pvc -n minecraft
```

Does the world survive? The PVC's age, and the PV's reclaim policy in
`kubectl --context k3d-dev get pv`, tell you. Pruning a HelmRelease is a
`helm uninstall`.

### 8.2 Profiling

This is the hard part, so it comes last. All of it runs on your machine;
`sudo` is yours to run.

1. Find the JVM. `^java` matters: without it `pgrep` matches the wrapper
   process:
   ```bash
   PID=$(pgrep -f '^java .*minecraft_server')
   ```
2. Where it waits, rather than where it runs:
   ```bash
   sudo /usr/share/bcc/tools/offcputime -p "$PID" 10
   ```
3. A CPU profile in folded format, 49 Hz for 30 seconds, while someone plays:
   ```bash
   mkdir -p ~/repos/personal/scratch/15
   sudo /usr/share/bcc/tools/profile -p "$PID" -F 49 -f 30 > ~/repos/personal/scratch/15/mc.folded
   ```
4. Java frames show as hex: the JIT-compiled code has no symbols. Have the
   JVM write a perf map, then put it where BCC looks on the host:
   ```bash
   # in the pod shell
   jcmd 1 Compiler.perfmap
   ```
   ```bash
   sudo cp /proc/$PID/root/tmp/perf-1.map /tmp/perf-$PID.map
   ```
   Inside the container the JVM is PID 1, so it wrote `perf-1.map`; BCC
   wants the host PID. Run step 3 again.
5. A flame graph:
   ```bash
   git clone https://github.com/brendangregg/FlameGraph ~/repos/personal/FlameGraph
   ~/repos/personal/FlameGraph/flamegraph.pl ~/repos/personal/scratch/15/mc.folded > ~/repos/personal/scratch/15/mc.svg
   cp ~/repos/personal/scratch/15/mc.svg ~/Downloads/   # Zen can only open files from there
   ```
6. Watch an OOM kill as it happens: lower the memory limit in base values,
   push, add load, and run `sudo /usr/share/bcc/tools/oomkill`. Compare what
   the cluster records: `describe pod` (or sofka's `X`) says `OOMKilled`,
   `oomkill` says which process the kernel chose and how big it was.

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Pod never logs `Done` | The first start downloads the server jar; pods have no external DNS | Check DNS from a pod; see [refresher 3](03-external-dns.md) |
| OOM-killed under load, not at start | Heap plus JVM overhead is over the limit | Lower `memory` or raise `resources.limits.memory` |
| Java frames still hex in the profile | The perf map is a snapshot: methods compiled after `jcmd` ran aren't in it | Run `jcmd 1 Compiler.perfmap` again, and copy the map again |
| `pgrep` finds the wrong PID | It matched the wrapper process | Anchor it: `'^java .*minecraft_server'` |

> [!WARNING]
> Port 25565 is reachable from your LAN. That's how friends join, and also
> anyone else on the network.

> [!CAUTION]
> The world lives on one node's `local-path` disk and goes with the cluster.

## 10. Exercises

1. Compare `tps` with 1 and 5 players, and find the difference in the flame
   graph.
2. `sudo /usr/share/bcc/tools/biolatency 10` while the world saves.
3. Harder: count the JVM's syscalls by type for 10 seconds, then explain the
   top three:
   ```bash
   sudo bpftrace -e "tracepoint:syscalls:sys_enter_* /pid == $PID/ { @[probe] = count(); } interval:s:10 { exit(); }"
   ```

## 11. Summary

- One HelmRelease runs a stateful JVM server with its world on a
  PersistentVolumeClaim, reached through a k3d-mapped NodePort.
- The JVM is a host process: BCC and bpftrace profile it directly, with a
  perf map for Java symbols.
- [Refresher 16](16-chaos.md) breaks the shop on purpose.

**Further reading**

- [itzg Minecraft server charts](https://github.com/itzg/minecraft-server-charts)
- [itzg/minecraft-server documentation](https://docker-minecraft-server.readthedocs.io/)
- [BPF Performance Tools (book)](https://www.brendangregg.com/bpf-performance-tools-book.html)
- [FlameGraph](https://github.com/brendangregg/FlameGraph)
