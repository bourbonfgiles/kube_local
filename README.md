# kube_local

A Kubernetes playground: a local cluster built to mirror EKS wherever it
can, run entirely through GitOps, with a written refresher for every product
on it.

| | |
| --- | --- |
| [Refreshers](docs/README.md) | 17 written, a mesh stub, 4 planned: Cilium, Flux, ExternalDNS, cert-manager, SOPS, Flux Operator, monitoring, registry, image promotion, Flagger, OpenTelemetry, Istio ambient, KEDA, Karpenter, BPF profiling, Chaos Mesh, admission |
| [Decisions](docs/adr/README.md) | What was picked, what it costs, what changes on EKS |
| [CI](.github/workflows/validate.yaml) | Every Flux layer built offline and validated against Kubernetes and CRD schemas |

![Git, run by Flux: source-, kustomize- and helm-controller apply the platform (infrastructure/) and workloads (apps/), served through the Cilium Gateway on HTTPS *.kube.internal](docs/images/readme-gitops.svg)

## Here and on EKS

| Concern | Here | On EKS | Refresher |
| --- | --- | --- | --- |
| Nodes | k3d on rootful Podman; EKS-style node names, zone and instance-type labels | Managed node groups | Platform |
| Pod network, Services | Cilium, kube-proxy replacement | VPC CNI, or Cilium | 1 |
| Load balancer | Cilium LB-IPAM with L2 announcements | NLB or ALB through the AWS Load Balancer Controller | 1 |
| Ingress | Gateway API on Cilium | Gateway API on the Load Balancer Controller, or Cilium | 1 |
| GitOps | Flux, run by Flux Operator | Flux, or Argo CD managed by EKS Capabilities | 2, 6 |
| DNS | BIND, RFC2136 with a TSIG key | Route53, with an IAM role | 3 |
| Certificates | cert-manager with a private CA limited to `.internal` | ACM on the load balancer, or cert-manager with Let's Encrypt or AWS Private CA | 4 |
| Secrets | SOPS with age | SOPS with KMS, or External Secrets with Secrets Manager | 5 |
| Metrics | Prometheus and Grafana | The same, or Amazon Managed Prometheus and Grafana | 7 |
| Registry | k3d's registry | ECR, with pull-through cache | 8 |
| Mesh | Istio ambient (planned) | The same | 12 |
| Node autoscaling | Karpenter on KWOK nodes | Karpenter on EC2 | 14 |
| Admission | `MutatingAdmissionPolicy`; webhooks reached over the pod network | The same; webhooks need a path from the control plane, or `hostNetwork` with an overlay CNI | 17 |
| Workload IAM | IRSA against a real AWS account (planned) | Pod Identity, or IRSA | 19 |
| Deprecated APIs | An alert on the API server's metric (planned) | Cluster insights | 20 |
| Self-service | kro (planned) | kro through EKS Capabilities | 21 |

## The platform layer

This repo starts from a bare cluster: the dotfiles repo creates it with no
CNI, and `bootstrap.sh` makes it ready for Flux. Everything after that is in
Git and applied by Flux, following [docs/](docs/README.md).

## Contents

```text
overlays/local/               Everything that only exists because this is k3d.
  bootstrap.sh                Gateway API CRDs, Cilium, LB pool, local DNS.
  lb-ipam.yaml                LoadBalancer IP pool on the k3d node network.
  dns/bind.yaml               BIND serving kube.internal (stand-in for Route53).
  dns/tsig-secret.sh          TSIG key BIND accepts updates with: Git's (SOPS) if it
                              decrypts, else a new one. Never in Git in plain text.
  dns/coredns-custom.yaml     Pods resolve kube.internal through BIND.
clusters/, infrastructure/,   What Flux applies, in layers.
  apps/
docs/                         Refreshers: each product, compared by hand, then installed with Flux.
  adr/                        Decisions behind the platform.
.github/renovate.json5        Renovate: Flux sources and charts, actions, the Gateway API and bind9 pins.
.github/validate.sh           Builds every Flux Kustomization offline and runs kubeconform.
.github/workflows/            Runs validate.sh on pull requests and on master.
```

`bootstrap.sh` installs Cilium with the version and values Flux uses: the
HelmRelease's pin and the `values.yaml` of its two ConfigMaps, base then dev.
No Kustomize.

## Usage

```bash
# dotfiles (zsh function): empty cluster, nodes NotReady
kube-create

# here: platform
./overlays/local/bootstrap.sh
```

`bootstrap.sh` is re-runnable and only targets the `k3d-dev` context.

![What bootstrap.sh does: empty cluster, Gateway API CRDs, Cilium with Flux's version and values, nodes Ready with the LB pool, TSIG key and BIND, ready for Flux](docs/images/readme-bootstrap.svg)

## What the cluster provides

| Capability | Detail |
| --- | --- |
| Nodes | `controlplane` (etcd, tainted `NoSchedule`) + 3 workers named like EKS (`i-0a1b2c3d4e5f60001.eu-west-2.compute.internal`), labelled `eu-west-2a/b/c`, `m5.large`, nodegroup `general` |
| Kubernetes | k3s 1.36 |
| CNI and Services | Cilium (pinned in its HelmRelease), kube-proxy replacement, vxlan tunnel |
| Gateway API | Standard CRDs (pinned in `bootstrap.sh`), GatewayClass `cilium` |
| LoadBalancer | Cilium LB-IPAM + L2 announcements, `10.89.0.200-250`, reachable from the host |
| DNS zone | BIND for `kube.internal` on `10.89.0.250`, empty, RFC2136 updates with TSIG key `externaldns` (`hmac-sha256`) |
| Name resolution | Pods via CoreDNS forward; host via resolved on `k3d0` (Linux) |
| Observability | Hubble relay + UI, `bpf.monitorAggregation: none` |
| Storage | k3s `local-path`, `WaitForFirstConsumer` |
| Metrics | k3s `metrics-server`, so `kubectl top` and HPAs work |
| Registry | Push to `localhost:5050` from the host; pull as `k3d-registry.localhost:5000` in pods |
| Host ports | 25565 to NodePort 30000; 30001-30004 straight through. LAN-reachable |
| API server | `127.0.0.1` only |

### Cilium settings

Base (`infrastructure/base/cilium/values.yaml`): `kubeProxyReplacement: true`,
`gatewayAPI.enabled: true`, Hubble relay, UI and metrics,
`bpf.monitorAggregation: none`, Prometheus metrics and ServiceMonitors.
`bootstrap.sh` turns the ServiceMonitors off until their CRDs exist.

Local (`infrastructure/dev/cilium/values.yaml`):

| Setting | Why |
| --- | --- |
| `k8sServiceHost: ${K8S_SERVICE_HOST}`, `k8sServicePort: 6443`; `bootstrap.sh` puts the server node's IP in ConfigMap `flux-system/cluster-vars`, and Kustomization `infra-dev` substitutes it (`spec.postBuild.substituteFrom`) | No kube-proxy, so Cilium needs the API server address directly. An IP, because `k3d-dev-serverlb` needs Podman's DNS, which can lag at start and leave the operator without Gateway API. |
| `routingMode: tunnel`, vxlan | k3d doesn't install pod CIDR routes on nodes. |
| `l2announcements.enabled` | Stands in for a cloud load balancer, with `lb-ipam.yaml`. |
| `cgroup.autoMount.enabled: false`, `cgroup.hostRoot: /sys/fs/cgroup` | k3d nodes don't propagate mounts; without this, ClusterIPs fail with `network is unreachable`. |
| `ipam` pool `10.42.0.0/16` | Cilium's default `cluster-pool` mode, on k3s's pod range: the default `10.0.0.0/8` overlaps the node network. Set when the cluster is built, never on a running one. |
| `operator.replicas: 1` | One server node. |

## Shared values

The cluster name, network, DNS address and registry are shared with dotfiles
and os_build. The list is in [how the repos fit, in dotfiles' kubernetes.md](https://github.com/bourbonfgiles/dotfiles/blob/master/kubernetes.md#how-the-repos-fit).

## Working with the cluster

Run these from this repo on your machine. Every command names the cluster
(`--context k3d-dev`, or `--kube-context` for helm) so it can't hit a work
context.

| To | Run |
| --- | --- |
| Node containers | `kpodman ps` (plain `podman` is rootless and sees nothing) |
| Cilium health | `cilium status --context k3d-dev` |
| Live flows | `cilium --context k3d-dev hubble port-forward` in one terminal, `hubble observe -f` in another |
| Hubble UI | `cilium --context k3d-dev hubble ui` |
| Query BIND | `dig @10.89.0.250 <name>.kube.internal` |
| Read the TSIG secret | `kubectl --context k3d-dev -n dns get secret externaldns-tsig -o jsonpath='{.data.secret}' \| base64 -d` |

## Bump Cilium or Gateway API

Renovate opens the PRs; nothing tests them but these checks, on the live
cluster.

| Pin | Where | Who applies it |
| --- | --- | --- |
| Cilium | `chart.spec.version` in `infrastructure/base/cilium/release.yaml` | Flux. `bootstrap.sh` reads the same pin for a new cluster |
| Gateway API CRDs | `GATEWAY_API_VERSION` in `overlays/local/bootstrap.sh` | `bootstrap.sh` |

Cilium: merge the Renovate PR, let Flux upgrade, then check:

```bash
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get helmrelease cilium -n kube-system -w
cilium status --context k3d-dev
kubectl --context k3d-dev get gatewayclass cilium
dig @10.89.0.250 kube.internal SOA +short
```

Fail: revert the merge, and Flux rolls Cilium back.

```bash
git -C ~/repos/personal/kube_local pull
git -C ~/repos/personal/kube_local revert --no-edit -m 1 \
  "$(git -C ~/repos/personal/kube_local log --merges -1 --format=%H --grep=/renovate/cilium)"
git -C ~/repos/personal/kube_local push
```

Gateway API: run the PR's `bootstrap.sh` before merging:

```bash
git -C ~/repos/personal/kube_local fetch
git -C ~/repos/personal/kube_local switch <renovate branch>
~/repos/personal/kube_local/overlays/local/bootstrap.sh
cilium status --context k3d-dev
kubectl --context k3d-dev get gatewayclass cilium
dig @10.89.0.250 kube.internal SOA +short
git -C ~/repos/personal/kube_local switch master
```

| Check | Pass |
| --- | --- |
| HelmRelease `cilium` | `Ready` `True` at the new version |
| `bootstrap.sh` | Exits 0 |
| `cilium status` | All OK, no errors |
| GatewayClass `cilium` | `ACCEPTED` `True` |
| `dig` | Returns the SOA record |

Pass: merge the Gateway API PR. Fail: comment on the PR and run `bootstrap.sh`
from `master`. Older CRDs don't always apply over newer ones; if it doesn't
recover, `kube-delete` and `kube-create`.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Nodes stay `NotReady` | No CNI yet | Run `bootstrap.sh`. |
| GatewayClass `cilium` missing | CRDs applied after the Cilium operator started | `kubectl --context k3d-dev -n kube-system rollout restart deploy/cilium-operator` |
| ClusterIPs `network is unreachable` | cgroup settings changed on a live cluster; Cilium keeps its pinned hooks | Rebuild the cluster. |
| `type: LoadBalancer` stuck `<pending>` | `lb-ipam.yaml` not applied, or range outside the network | `kpodman network inspect k3d-dev`, re-run `bootstrap.sh`. |
| Route returns 503 after adding NetworkPolicies | Cilium's Gateway reaches pods from the `ingress` identity, which a plain `NetworkPolicy` can't select | `CiliumNetworkPolicy` with `fromEntities: [ingress]`. Hubble shows no `DROPPED`; Envoy refuses it. |
| External lookups from pods stall | The host's LAN search domain reached pods | A pod's `/etc/resolv.conf` should list only cluster search domains. |
| `kube.internal` doesn't resolve on the host | `kube-internal-dns` not active | `systemctl status kube-internal-dns`, `resolvectl status k3d0`. |
| Records vanish after BIND restarts | Zone lives in an `emptyDir` | Whatever writes records (ExternalDNS) re-syncs. |
| `k3d cluster create` fails reading logs | Podman's journald log reader | `kube-create` and `kube-up` retry. |
| Pods can't pull `localhost:5050/...` | That name is the host's | Use `k3d-registry.localhost:5000/...`. |
| `curl` from a pod to `k3d-registry.localhost` is refused | curl sends every `*.localhost` name to `127.0.0.1` | Test with `wget` or `curl --resolve`; Flux and containerd resolve it normally. |

## Not emulated

- Pod Identity: its agent calls an API only EKS clusters have. IRSA can be
  done against a real AWS account (refresher 19, planned).
- Route53: BIND over RFC2136. LocalStack's Route53 DNS needs a paid plan.
- EBS: `local-path` only.
- NLB/ALB: L2 announcements.

BPF tools run on the host against pod processes: rootful Podman shares the
host's PID view. For a JVM, `-XX:+PreserveFramePointer` keeps stacks walkable.
