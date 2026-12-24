# 12. Istio ambient, beside Cilium (stub)

> [!NOTE]
> A stub. The choice is made (below); the refresher still needs writing in the
> usual layout: by hand for comparison, configure, deploy, verify,
> experiment, exercises. The options stay as the reasoning behind it.

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

mTLS with workload identity between the shop's services, L7 policy where
it's wanted, and WireGuard encrypting what isn't meshed.

**Encryption and identity are different problems, solved by different layers.**

**Why:** [refresher 4](04-cert-manager.md)'s HTTPS stops at the Gateway. From
there to the Service, and between every pod, traffic is plain HTTP over
VXLAN on `k3d0`.

![Istio ambient at L7 (ztunnel, waypoints, istiod) on top of Cilium at L3/L4 (CNI, kube-proxy replacement, NetworkPolicy, Gateway API, Hubble, WireGuard)](images/12-istio-ambient.svg)

## 1. Concepts

Cilium has encryption and mutual authentication switched off today:

```bash
helm --kube-context k3d-dev get values cilium -n kube-system -a -o json | jq '{encryption: .encryption.enabled, mutualAuth: .authentication.mutual.spire.enabled}'
```

Two separate problems hide in "mTLS between services":

| Problem | Question it answers | Solved by |
| --- | --- | --- |
| Encryption in transit | Can anyone on the wire read it? | Cilium WireGuard or IPsec, or a mesh's mTLS |
| Workload identity | Is the caller really `checkout`, and may it call `POST /orders`? | A mesh (SPIFFE identity in a certificate), or Cilium mutual auth |

Cilium stays the CNI whatever is chosen: every mesh needs a CNI underneath.
The choice is what sits beside it or on top.

### The options

| Option | What it adds | Pros | Cons |
| --- | --- | --- | --- |
| **A. Cilium WireGuard** | `encryption.type: wireguard` | Values change only; kernel datapath, near-zero cost; no certificates; covers every pod, meshed or not | No identity; traffic between pods on the same node isn't encrypted (it never leaves the node); L7 untouched |
| **B. Cilium IPsec** | `encryption.type: ipsec` and a key Secret | Same coverage as A; the usual answer when FIPS-approved ciphers are required | A key to create and rotate (SOPS, refresher 5); more overhead and more to go wrong than WireGuard |
| **C. A + Cilium mutual auth** | SPIRE in the cluster, `authentication.mode: required` on policies | Workload identity without a mesh; stays one vendor | Beta; authenticates but doesn't encrypt on its own, so it leans on A; small community compared with Istio |
| **D. A + Cilium service mesh** | Per-node Envoy for L7, Gateway API GAMMA routes on Services | No new control plane; L7 traffic splitting and policy through kinds already in use; Hubble keeps L7 visibility | No mTLS identity beyond C; thinner on retries and timeouts than Istio; less common on EKS |
| **E. Istio ambient** | ztunnel per node (L4 mTLS), waypoint proxies where L7 is wanted | Real SPIFFE mTLS per ServiceAccount; AuthorizationPolicy on identity and path; retries, timeouts, fault injection; no sidecars; what most EKS shops mean by "mesh" | A second control plane; Cilium values to make room for it (below); Hubble goes blind at L7 for meshed traffic; more memory |
| **F. Istio sidecar** | An Envoy in every pod | The most mature and documented mode | A proxy per pod: memory, restarts to inject, slower rollouts. Ambient replaces it for new installs |
| **G. Linkerd** | A small Rust proxy per pod | Simplest mesh to run; mTLS on by default; light | Sidecars; stable releases come from Buoyant, open source is edge releases only; smaller feature set than Istio |

Combinations worth naming:

| Combination | When |
| --- | --- |
| A alone | "Encrypt in transit" is the whole requirement |
| A + E | Encryption for everything, identity and L7 for meshed services. WireGuard then double-encrypts meshed traffic: keep it only for what's outside the mesh, or for a compliance rule with no exceptions |
| E alone | The usual EKS pattern: mesh traffic is mTLS, AWS Nitro hardware encrypts between instances anyway |
| C + D | All-Cilium, if staying with one vendor matters more than maturity |

### The questions behind it

| Question | If yes |
| --- | --- |
| Is "encrypted in transit" the whole requirement? | A |
| Do callers need to prove who they are, and policy name them? | E (or C to stay all-Cilium) |
| Are retries, timeouts and fault injection wanted without code? | E |
| Must Hubble keep seeing HTTP for every service? | A, C or D |
| Is the goal what you'll most likely meet on EKS? | E, with or without A |

### Decided

| Question | Choice |
| --- | --- |
| Mesh | **E, Istio ambient**: what EKS shops mean by a mesh, no sidecars |
| Encryption for the rest | **A, Cilium WireGuard**, as a section of this refresher |
| Who owns the edge | The Cilium Gateway stays. Entry services (`frontend-proxy`) are `PERMISSIVE`, everything behind them `STRICT`. Moving the edge to Istio's Gateway is an exercise |
| What gets meshed | Namespaces opt in with the label `istio.io/dataplane-mode: ambient`. Keep the namespace used for BPF work (refresher 15) out, so the book's tools see one connection, not two |
| Why it's here | After the OTel Demo (refresher 11), so KEDA, chaos and the platform refresher run on a meshed estate |

The reasoning is in [ADR 0004: Istio ambient beside Cilium](adr/0004-istio-ambient.md).

## 2. On EKS

- The AWS VPC CNI encrypts nothing. Current Nitro instance types encrypt
  traffic between each other in hardware, which covers some "in transit"
  requirements without any of this.
- Common setups: VPC CNI + Istio; Cilium (chained with the VPC CNI or
  replacing it) + Istio; Cilium with WireGuard where the CNI is Cilium.
- VPC Lattice handles service-to-service across VPCs and accounts, outside
  the cluster. AWS App Mesh is end of life: nothing new on it.
- Istio's identities can come from its own CA or from AWS Private CA through
  cert-manager.

## 3. Prerequisites

![Prerequisites: refreshers 0 to 11 done, the OpenTelemetry Demo as traffic to mesh; kubectl, helm, flux, cilium, hubble, istioctl, tcpdump, sofka or k9s](images/12-prerequisites.svg)

The shop is from [refresher 11](11-otel-demo.md). For option E `istioctl`, for G `linkerd`; `tcpdump` is in the base image. Check the shop:

```bash
kubectl --context k3d-dev get pods -n otel-demo
```

Expected: every pod Running.

## 5. Configure: what it touches

| Area | A, B | C | D | E | F, G |
| --- | --- | --- | --- | --- | --- |
| Cilium values (`infrastructure/base/cilium/values.yaml`) | `encryption.*` | `authentication.mutual.*` | `envoy.*`, GAMMA | `socketLB.hostNamespaceOnly: true`, `cni.exclusive: false` | `cni.exclusive: false` |
| Rebuild (`kube-delete` / `kube-create`) | No. Every Cilium agent restarts: a short traffic drop | No | No | No | No |
| New charts | None | SPIRE (Cilium's chart) | None | `base`, `istiod`, `istio-cni`, `ztunnel` | Istio or Linkerd charts |
| Hubble L7 and `httpV2` metrics (refreshers 7, 10) | Kept | Kept | Kept | Lost for meshed traffic | Lost for meshed traffic |
| Flagger (refresher 10) | Unchanged | Unchanged | Unchanged | Move to Istio's metrics, or keep canaries on Gateway traffic | Same as E |
| OTel Demo (refresher 11) as the test estate | Yes | Yes | Yes | Yes: mesh one namespace first | Yes |
| Memory | None | SPIRE server and agents | Envoy per node | ztunnel per node, istiod, waypoints | A proxy per pod |

> [!WARNING]
> Wrong Cilium values take the network down, and Flux with it. The recovery
> is the one in [refresher 2](02-flux.md) step 6.2: suspend
> the HelmRelease, fix the values in Git, rerun `bootstrap.sh`, push,
> resume. `bootstrap.sh` installs the values in your clone, so Git comes
> first.

## 7. Verify

The refresher, once written, proves the change the same way whatever it is:

| Check | Shows |
| --- | --- |
| `tcpdump -i k3d0` before and after | Plain HTTP on the wire, then not |
| `cilium --context k3d-dev encrypt status` | WireGuard (A) or IPsec (B) active |
| Hubble, or `istioctl` for E | Who called whom, and with which identity |

## 12. Summary

- Encryption and workload identity are separate problems.
- The choice: Istio ambient for identity and L7, Cilium WireGuard for the
  rest, the Cilium Gateway kept at the edge.
- [Refresher 13](13-keda.md) scales the shop's Kafka consumer with KEDA.

**Further reading**

- [Cilium WireGuard encryption](https://docs.cilium.io/en/stable/security/network/encryption-wireguard/)
- [Cilium mutual authentication](https://docs.cilium.io/en/stable/network/servicemesh/mutual-authentication/mutual-authentication/)
- [Cilium GAMMA support](https://docs.cilium.io/en/stable/network/servicemesh/gateway-api/gamma/)
- [Istio ambient overview](https://istio.io/latest/docs/ambient/overview/)
- [Istio ambient platform prerequisites](https://istio.io/latest/docs/ambient/install/platform-prerequisites/)
- [Linkerd](https://linkerd.io/)
