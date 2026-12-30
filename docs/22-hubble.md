# 22. Troubleshooting with Hubble

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

A way from "A can't reach B" to the policy that fixes it: a refused
connection between two namespaces, found in Hubble, explained, and allowed
from Git.

**The caller only sees a timeout. Hubble sees who was refused, where and why.**

**Why:** a dropped packet leaves nothing in either pod's logs. Without
flows, a policy, a wrong port and a dead pod all look the same.

![From a timeout to a fix: the caller times out, hubble observe finds the drop, the flow gives both identities, the port and the direction, sofka shows the policies selecting the target, and a CiliumNetworkPolicy in Git allows it](images/22-hubble.svg)

## 1. Concepts

[Refresher 1](01-cilium.md) introduced Hubble. These are its parts:

| Part | Where | Does |
| --- | --- | --- |
| Hubble server | In every `cilium` agent pod | Keeps that node's last 4,095 flows in memory |
| Hubble Relay | Deployment `hubble-relay` | Asks every node, and answers as one |
| `hubble` | Your machine | Queries Relay through a port-forward |
| Hubble UI | Deployment `hubble-ui` | A live service map, per namespace |
| Metrics | Service `hubble-metrics` | Counters in Prometheus, which outlive the flows ([refresher 7](07-monitoring.md)) |

Flows aren't Kubernetes objects, so sofka and k9s can't list them. They show
the other half: the endpoints, identities and policies a flow refers to.

### Reading a flow

**Example only: one flow**
```text
flagger-system/flagger-7c7cc4c89-qh7jz:46774 (ID:20423) <> flux-system/source-controller-74c5846f94-hbjjq:9090 (ID:31760) policy-verdict:none INGRESS DENIED (TCP Flags: SYN)
```

| Piece | Means |
| --- | --- |
| `flagger-system/flagger-…:46774` | Source pod and port |
| `->`, `<-`, `<>` | Request, reply, or direction not known |
| `(ID:31760)` | The pod's identity: a number for its set of labels. Policies match identities, not IPs |
| `(ingress)`, `(host)`, `(remote-node)`, `(world)` | Reserved identities: the Gateway, this node, another node, outside the cluster |
| `:9090` | The **pod's** port. The Service's port is already translated |
| `policy-verdict:none` | No rule matched. A match says how, such as `L3-Only` or `all` |
| `INGRESS DENIED` | Refused on the way in to the target. `EGRESS` means on the way out of the source |

### What Hubble doesn't see

- **HTTP** shows only for traffic Envoy handles: through the Gateway, or
  under an L7 policy.
- **DNS names** show only under a policy with DNS rules (7.1).
- **The past.** Each node keeps 4,095 flows, minutes on a busy one. Look
  soon after the failure, or follow with `-f` and repeat it.

## 2. On EKS

Hubble comes with Cilium, so it's there only if Cilium is: as the CNI, or
chained to the VPC CNI. With the VPC CNI alone, its network policy agent
logs verdicts on each node and can send them to CloudWatch, and VPC Flow
Logs show IPs and ports, not pods.

## 3. Prerequisites

![Prerequisites: Hubble Relay and UI (refresher 1), the flux-system policies (refresher 6), Flagger (refresher 10); kubectl, cilium, hubble, flux, git, jq, sofka or k9s](images/22-prerequisites.svg)

From [refresher 1](01-cilium.md), [refresher 6](06-flux-operator.md) and [refresher 10](10-flagger.md); tools from [refresher 0](00-tools.md). Check them:

```bash
cilium --context k3d-dev status | grep -i hubble
kubectl --context k3d-dev get networkpolicies,ciliumnetworkpolicies -n flux-system
```

Expected: Hubble Relay `OK`, four NetworkPolicies and
`flux-web-from-gateway`.

> [!IMPORTANT]
> If your machine has slept since Cilium started, Hubble can miss most flows
> (section 8). Restart the agents first; running connections carry on:
>
> ```bash
> kubectl --context k3d-dev -n kube-system rollout restart ds/cilium
> kubectl --context k3d-dev -n kube-system rollout status ds/cilium
> ```

## 4. Open Hubble

**The CLI.** `-P` opens the port-forward for the one command, so there's no
second terminal:

```bash
hubble observe -P --kube-context k3d-dev -n flux-system --last 5
```

For a longer session, leave the port-forward running in one terminal and
drop both flags in the other:

```bash
cilium --context k3d-dev hubble port-forward     # terminal 1, leave running
hubble status                                    # terminal 2
```

**Example only: expected output**
```text
Healthcheck (via localhost:4245): Ok
Current/Max Flows: 16,380/16,380 (100.00%)
Flows/s: 27.87
Connected Nodes: 4/4
```

The rest of this refresher uses that session.

**The UI.** From sofka / k9s: `:svc kube-system`, `Shift-f` on `hubble-ui`
with local port `12000`, then <http://localhost:12000> and pick a namespace.
Or, in one command that opens the browser:

```bash
cilium --context k3d-dev hubble ui
```

**The filters worth knowing.** They combine, and `-f` follows:

| To see | Filter |
| --- | --- |
| Everything touching a namespace | `-n flux-system` |
| One direction | `--from-namespace flagger-system --to-namespace flux-system` |
| One workload | `--to-pod flux-system/source-controller`: a name prefix, so no hash |
| By label or identity | `--to-label app=source-controller`, `--to-identity 31760` |
| Only what policy refused | `--drop-reason-desc POLICY_DENIED` |
| Requests, or only failing ones | `--protocol http`, `--http-status 5+` |
| Which policy decided | `--type policy-verdict --print-policy-names` |
| Everything as data | `-o json`, for `jq` |

Requests through the Gateway, for example:

```bash
curl -s -o /dev/null https://flux.kube.internal/
hubble observe -n flux-system --protocol http --last 2
```

**Example only: expected output**
```text
10.89.0.1:33330 (ingress) -> flux-system/flux-operator-777f5d4d7d-qqm5s:9080 (ID:38837) http-request FORWARDED (HTTP/1.1 GET https://flux.kube.internal/)
10.89.0.1:33330 (ingress) <- flux-system/flux-operator-777f5d4d7d-qqm5s:9080 (ID:38837) http-response FORWARDED (HTTP/1.1 200 0ms (GET https://flux.kube.internal/))
```

## 5. Trace a refused connection

### 5.1 The symptom

Flagger's pod calls two Services in `flux-system`:

```bash
kubectl --context k3d-dev -n flagger-system exec deploy/flagger -- wget -qO /dev/null -T 5 http://flux-operator.flux-system:9080/ && echo reached
kubectl --context k3d-dev -n flagger-system exec deploy/flagger -- wget -qO /dev/null -T 5 http://source-controller.flux-system/
```

Expected: `reached`, then:

**Example only: expected output**
```text
wget: download timed out
command terminated with exit code 1
```

A timeout, not `connection refused`: something swallowed the packet. The
name resolved, or `wget` would have said `bad address`.

### 5.2 The drop

```bash
hubble observe --from-namespace flagger-system --drop-reason-desc POLICY_DENIED --last 2
```

**Example only: expected output**
```text
flagger-system/flagger-7c7cc4c89-qh7jz:46774 (ID:20423) <> flux-system/source-controller-74c5846f94-hbjjq:9090 (ID:31760) policy-verdict:none INGRESS DENIED (TCP Flags: SYN)
flagger-system/flagger-7c7cc4c89-qh7jz:46774 (ID:20423) <> flux-system/source-controller-74c5846f94-hbjjq:9090 (ID:31760) Policy denied DROPPED (TCP Flags: SYN)
```

That answers four questions at once:

| Question | Answer |
| --- | --- |
| Is it policy, or is the pod broken? | Policy: `Policy denied` |
| Which side's policy? | The target's: `INGRESS` |
| Why? | `policy-verdict:none`: policies select the pod, and no rule allows this caller |
| Which port must a rule name? | `9090`, the pod's, though the call went to the Service's port 80 |

### 5.3 The policies in force

```bash
kubectl --context k3d-dev get networkpolicies,ciliumnetworkpolicies -n flux-system
kubectl --context k3d-dev get ciliumendpoints -n flux-system
```

sofka / k9s: `:networkpolicies flux-system`, `:ciliumnetworkpolicies
flux-system` and `:ciliumendpoints flux-system`; `d` on each

| Policy | Allows in |
| --- | --- |
| `allow-egress` | Pods in `flux-system`, any port |
| `allow-scraping` | Any pod, port 8080 |
| `allow-webhooks` | Any pod, port 9292, to notification-controller |
| `flux-operator-web` | Any pod, port 9080, to flux-operator |
| `flux-web-from-gateway` | The Gateway, port 9080, to flux-operator |

flux-operator answered because of `flux-operator-web`. Nothing allows port
9090 from another namespace, so source-controller stayed silent.

The labels a rule can match are the identity's:

```bash
kubectl --context k3d-dev get ciliumidentity 20423 -o yaml
```

Use the ID from your own flow. sofka / k9s: `:ciliumidentities`, then `y`

## 6. Allow it, from Git

| Kind | Name | File | Change |
| --- | --- | --- | --- |
| CiliumNetworkPolicy | `flux-system/source-controller-from-flagger` | `infrastructure/base/flux-operator/flagger-policy.yaml` | New, removed at the end |

**Problem:** no rule lets Flagger's identity reach source-controller.

**Change:** one rule: that caller, that target, that port.

**Write `infrastructure/base/flux-operator/flagger-policy.yaml`**
```yaml
# infrastructure/base/flux-operator/flagger-policy.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: source-controller-from-flagger
  namespace: flux-system
spec:
  endpointSelector:
    matchLabels:
      app: source-controller
  ingress:
    - fromEndpoints:
        - matchLabels:
            k8s:io.kubernetes.pod.namespace: flagger-system
            app.kubernetes.io/name: flagger
      toPorts:
        - ports:
            - port: "9090"
              protocol: TCP
```

| Field | Why |
| --- | --- |
| `endpointSelector` | The target. The policy lives in the target's namespace, because the drop was `INGRESS` |
| `io.kubernetes.pod.namespace` | Without it, `fromEndpoints` only matches pods in the policy's own namespace |
| `port: "9090"` | The port from the flow, not the Service's 80 |

```bash
git pull
git add infrastructure/
git commit -m "Flagger may reach source-controller"
git push
flux --context k3d-dev reconcile kustomization infra-base --with-source
```

Repeat the second call from 5.1, then ask which policy decided:

```bash
hubble observe --from-namespace flagger-system --to-pod flux-system/source-controller --type policy-verdict --print-policy-names --last 1
```

Expected: `wget` answers at once instead of timing out. Any HTTP answer is a
pass, a `404` included: the request reached source-controller. The flow now reads `INGRESS ALLOWED
BY source-controller-from-flagger`.

Flagger doesn't need this access, so take it away again:

```bash
git pull
git rm infrastructure/base/flux-operator/flagger-policy.yaml
git commit -m "Remove the Flagger policy"
git push
flux --context k3d-dev reconcile kustomization infra-base --with-source
```

## 7. Experiment

Each row is one commit, then its revert.

| Change | File | Result |
| --- | --- | --- |
| In the policy above, `port: "80"` | `infrastructure/base/flux-operator/flagger-policy.yaml` | Still refused, and the flow still says `9090`: the Service trap from 5.2 |
| Delete `gateway-policy.yaml` | `infrastructure/base/flux-operator/gateway-policy.yaml` | The Flux UI hangs, and the drop's source is `(ingress)`, which has no pod or namespace to filter on. Use `--to-pod` |

### 7.1 See DNS names

**Problem:** lookups show as UDP to CoreDNS on port 53, without the name
that was asked for.

**Change:** a policy sending Flagger's DNS through Cilium's DNS proxy.
`enableDefaultDeny.egress: false` keeps it from blocking everything else.

**Write `infrastructure/base/flagger/dns-visibility.yaml`**
```yaml
# infrastructure/base/flagger/dns-visibility.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: flagger-dns-visibility
  namespace: flagger-system
spec:
  endpointSelector:
    matchLabels:
      app.kubernetes.io/name: flagger
  enableDefaultDeny:
    egress: false
  egress:
    - toEndpoints:
        - matchLabels:
            k8s:io.kubernetes.pod.namespace: kube-system
            k8s-app: kube-dns
      toPorts:
        - ports:
            - port: "53"
              protocol: ANY
          rules:
            dns:
              - matchPattern: "*"
```

Commit, push and reconcile `infra-base` as in section 6, repeat a call from
5.1, then:

```bash
hubble observe --from-namespace flagger-system --protocol dns --last 5
```

Expected: the queries by name, including the misses as the pod tries each
search domain. Remove the file the same way when you're done.

## 8. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Calls you just made don't show, though HTTP through the Gateway does | The machine slept while Cilium ran, and the agent now gets events from CPU 0 only. HTTP comes from Envoy, not that feed | Confirm below, then restart the agents as in section 3 |
| `unable to listen on any of the requested ports` with `-P` | A port-forward already holds 4245 | Drop `-P --kube-context k3d-dev`, or add `--port-forward-port 0` |
| `hubble` can't connect | No port-forward | `-P --kube-context k3d-dev`, or section 4's first terminal |
| No drop for a connection that fails | It isn't policy: no such Service, no ready endpoints, or nothing listening | `:svc` and `:endpointslices`, then the pod |
| `--protocol http` shows nothing | The traffic doesn't pass Envoy | Send it through the Gateway |
| `Unsupported L3 protocol DROPPED` | IPv6 router solicitations on an IPv4 cluster | Ignore them; `--drop-reason-desc POLICY_DENIED` leaves them out |
| The failure was an hour ago | The flows are gone | Metrics remain: `sum by (reason) (increase(hubble_drop_total[1h]))` in Prometheus |

Which CPUs an agent hears from, over ten seconds:

```bash
kubectl --context k3d-dev -n kube-system exec ds/cilium -c cilium-agent -- \
  timeout 10 cilium-dbg monitor --json | grep -oE 'CPU [0-9]+' | sort | uniq -c
```

Expected: several CPUs. Only `CPU 00` means events are being lost.

## 9. Exercises

1. Find every identity that talked to source-controller in the last minute.
2. Something reaches source-controller on port 9440 every few seconds, and no
   policy in 5.3 allows it. Find what it is, and why Cilium lets it in.
3. Write the `jq` that turns `--drop-reason-desc POLICY_DENIED -o json` into
   `source pod, target pod, port`, one line per pair.
4. Harder: do [refresher 11](11-otel-demo.md)'s exercise 5, the shop behind a
   default-deny, using only `hubble observe` to learn what to allow.

## 10. Summary

- A timeout with a `Policy denied` flow is policy. `INGRESS` or `EGRESS` says
  whose side to fix.
- Rules match identities and pod ports; the flow shows both.
- sofka shows the policies, endpoints and identities; `hubble` shows the
  traffic between them.
- Flows last minutes; `hubble_drop_total` in Prometheus lasts.
- [Refresher 12](12-istio-ambient.md) encrypts traffic with Istio, which hides
  its HTTP detail from Hubble.

**Further reading**

- [Hubble CLI](https://docs.cilium.io/en/stable/observability/hubble/hubble-cli/)
- [Hubble UI](https://docs.cilium.io/en/stable/observability/hubble/hubble-ui/)
- [Layer 7 and DNS visibility](https://docs.cilium.io/en/stable/observability/visibility/)
- [Exporting flows](https://docs.cilium.io/en/stable/observability/hubble/configuration/export/)
- [Cilium network policy language](https://docs.cilium.io/en/stable/security/policy/language/)
