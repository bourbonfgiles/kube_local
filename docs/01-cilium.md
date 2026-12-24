# 1. Cilium and Gateway API

## What we're building

A Gateway on `10.89.0.200`, an HTTPRoute splitting traffic between two
podinfo releases by path, header and weight, and Hubble showing every
request.

**One Gateway, many routes: Cilium is the network, the load balancer and the ingress.**

**Why:** Cilium is this cluster's networking, load balancing and ingress in
one. Every later refresher exposes its app through a Gateway, so routing has to
be understood before Flux starts managing it.

![curl reaches the LoadBalancer Service 10.89.0.200, then Gateway web, then HTTPRoute demo, which sends / to blue-podinfo and /green, the x-colour header or 10% to green-podinfo](images/01-gateway.svg)

This refresher stays by hand, in `~/repos/personal/scratch/01/`: Cilium must
exist before Flux can run. [Refresher 2](02-flux.md) moves the Gateway into Git.

## 1. Concepts

### Cilium

Cilium is the cluster's CNI: it gives every pod an address and moves packets
between them, with eBPF programs in each node's kernel rather than iptables
rules. Here it also replaces three things k3s would normally run:

| Job | Usually done by | Here |
| --- | --- | --- |
| Pod networking | flannel | Cilium, vxlan tunnel between nodes |
| ClusterIP Services | kube-proxy (iptables) | Cilium's eBPF service map |
| `type: LoadBalancer` | A cloud LB, or k3s servicelb | Cilium LB-IPAM hands out `10.89.0.200-250`; L2 announcements answer ARP for them |
| Ingress / Gateway | Traefik | Cilium's Gateway API, using an Envoy proxy it runs on each node |

`overlays/local/bootstrap.sh` installed all of this.

### Gateway API

The successor to `Ingress`. It splits one object into three, so each team
owns its part:

| Kind | Who owns it | Says |
| --- | --- | --- |
| `GatewayClass` | Whoever installs the implementation | "Gateways of class `cilium` are run by Cilium." Already exists. |
| `Gateway` | The platform team | "Listen on port 80 at one address, and accept routes from these namespaces." |
| `HTTPRoute` | The app team | "For host `demo.kube.internal`, send `/green` to this Service, everything else to that one." |

An HTTPRoute attaches to a Gateway with `spec.parentRefs`. The Gateway
decides whether to accept it (`spec.listeners[].allowedRoutes`), and both
report the result in their `status`. When something doesn't work, the
status says why.

### Hubble

Hubble reads the same eBPF datapath and shows every flow: who talked to whom,
on what port, whether it was forwarded or dropped, and for HTTP, the method,
path and status code.

## 2. On EKS

Cilium can be the CNI on EKS in place of the AWS VPC CNI, with the same
Gateway API. More commonly the AWS Load Balancer Controller implements
Gateway API with an ALB. The Gateway and HTTPRoute objects are the same
either way; only `gatewayClassName` changes.

## 3. Prerequisites

![Prerequisites: Cilium healthy and GatewayClass cilium accepted, both from bootstrap.sh; kubectl, helm, cilium, hubble, curl, jq, sofka or k9s on your machine](images/01-prerequisites.svg)

Both come from `bootstrap.sh`; the tools from [refresher 0](00-tools.md). Check them:

```bash
cilium --context k3d-dev status
kubectl --context k3d-dev get gatewayclasses
```

Expected: every Cilium component OK, and GatewayClass `cilium` `ACCEPTED True`.

## 4. Look around first

What `bootstrap.sh` turned on:

```bash
cilium --context k3d-dev config view | grep -iE 'gateway|kube-proxy|l2'
```

The Service table that replaces kube-proxy, from inside a Cilium agent: each
ClusterIP and its backends, in an eBPF map instead of iptables.

```bash
kubectl --context k3d-dev -n kube-system exec ds/cilium -c cilium-agent -- cilium-dbg service list
```

sofka / k9s: `:pods kube-system`, `s` on a `cilium-` pod (not the
operator), then `cilium-dbg service list`.

Hubble needs two terminals:

```bash
cilium --context k3d-dev hubble port-forward     # terminal 1, leave running
hubble observe -f                                 # terminal 2
```

`cilium --context k3d-dev hubble ui` opens the service map in a browser.

## 5. Configure, by hand

| Kind | Name | File or command |
| --- | --- | --- |
| Two Helm releases | `blue`, `green` in `demo` | `helm install` |
| Namespace, Gateway | `gateway`, `web` | `~/repos/personal/scratch/01/gateway.yaml` |
| HTTPRoute | `demo` in `demo` | `~/repos/personal/scratch/01/route.yaml` |

### 5.1 Two backends

**Problem:** routing needs two backends that answer differently.

**Change:** two podinfo releases. podinfo's page shows `ui.message`, so each
response names the release that answered.

```bash
helm --kube-context k3d-dev install blue oci://ghcr.io/stefanprodan/charts/podinfo \
  --version 6.7.1 -n demo --create-namespace --set ui.message=blue
helm --kube-context k3d-dev install green oci://ghcr.io/stefanprodan/charts/podinfo \
  --version 6.7.1 -n demo --set ui.message=green
kubectl --context k3d-dev get svc -n demo
```

Expected: Services `blue-podinfo` and `green-podinfo` on port 9898.

sofka / k9s: `:svc demo`

### 5.2 A Gateway

**Change:** a Gateway with one HTTP listener that accepts HTTPRoutes from
every namespace.

**Write `~/repos/personal/scratch/01/gateway.yaml`**
```yaml
# ~/repos/personal/scratch/01/gateway.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: gateway
---
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata:
  name: web
  namespace: gateway
spec:
  gatewayClassName: cilium
  listeners:
    - name: http
      protocol: HTTP
      port: 80
      allowedRoutes:
        namespaces:
          from: All
```

```bash
kubectl --context k3d-dev apply -f ~/repos/personal/scratch/01/gateway.yaml
kubectl --context k3d-dev get gateways -A -w
kubectl --context k3d-dev get svc -n gateway
```

Expected: `PROGRAMMED True` with an address, usually `10.89.0.200`, and the
LoadBalancer Service Cilium created for the Gateway.

sofka / k9s: `:gateways all`, then `:svc gateway`

### 5.3 A route: everything to blue

**Change:** an HTTPRoute for `demo.kube.internal` with one rule.

**Write `~/repos/personal/scratch/01/route.yaml`**
```yaml
# ~/repos/personal/scratch/01/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: demo
  namespace: demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
  hostnames: [demo.kube.internal]
  rules:
    - backendRefs:
        - name: blue-podinfo
          port: 9898
```

```bash
kubectl --context k3d-dev apply -f ~/repos/personal/scratch/01/route.yaml
curl -s -H 'Host: demo.kube.internal' http://10.89.0.200/ | jq .message
```

Expected: `"blue"`.

The next three steps each build on the last. Re-apply after each, and
predict the answer before running `curl`.

### 5.4 Path: `/green` to green, rewritten to `/`

**Change:** a rule matching `PathPrefix /green`, with a `URLRewrite` filter.
Without the filter, podinfo gets `/green`, which it doesn't serve.

**Replace `~/repos/personal/scratch/01/route.yaml`**

Before:
```yaml
# ~/repos/personal/scratch/01/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: demo
  namespace: demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
  hostnames: [demo.kube.internal]
  rules:
    - backendRefs:
        - name: blue-podinfo
          port: 9898
```

After:
```yaml
# ~/repos/personal/scratch/01/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: demo
  namespace: demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
  hostnames: [demo.kube.internal]
  rules:
    # ── new ──
    - matches:
        - path:
            type: PathPrefix
            value: /green
      filters:
        - type: URLRewrite
          urlRewrite:
            path:
              type: ReplacePrefixMatch
              replacePrefixMatch: /
      backendRefs:
        - name: green-podinfo
          port: 9898
    # ── end new ──
    - backendRefs:
        - name: blue-podinfo
          port: 9898
```

```bash
kubectl --context k3d-dev apply -f ~/repos/personal/scratch/01/route.yaml
curl -s -H 'Host: demo.kube.internal' http://10.89.0.200/green | jq .message
```

Expected: `"green"`.

### 5.5 Header: `x-colour: green` to green

**Change:** a rule matching a request header.

**Replace `~/repos/personal/scratch/01/route.yaml`**

Before:
```yaml
# ~/repos/personal/scratch/01/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: demo
  namespace: demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
  hostnames: [demo.kube.internal]
  rules:
    - matches:
        - path:
            type: PathPrefix
            value: /green
      filters:
        - type: URLRewrite
          urlRewrite:
            path:
              type: ReplacePrefixMatch
              replacePrefixMatch: /
      backendRefs:
        - name: green-podinfo
          port: 9898
    - backendRefs:
        - name: blue-podinfo
          port: 9898
```

After:
```yaml
# ~/repos/personal/scratch/01/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: demo
  namespace: demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
  hostnames: [demo.kube.internal]
  rules:
    - matches:
        - path:
            type: PathPrefix
            value: /green
      filters:
        - type: URLRewrite
          urlRewrite:
            path:
              type: ReplacePrefixMatch
              replacePrefixMatch: /
      backendRefs:
        - name: green-podinfo
          port: 9898
    # ── new ──
    - matches:
        - headers:
            - name: x-colour
              value: green
      backendRefs:
        - name: green-podinfo
          port: 9898
    # ── end new ──
    - backendRefs:
        - name: blue-podinfo
          port: 9898
```

```bash
kubectl --context k3d-dev apply -f ~/repos/personal/scratch/01/route.yaml
curl -s -H 'Host: demo.kube.internal' -H 'x-colour: green' http://10.89.0.200/ | jq .message
```

Expected: `"green"`.

### 5.6 Weights: 90/10 split on the catch-all

**Change:** two weighted `backendRefs` on the last rule.

**Replace `~/repos/personal/scratch/01/route.yaml`**

Before:
```yaml
# ~/repos/personal/scratch/01/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: demo
  namespace: demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
  hostnames: [demo.kube.internal]
  rules:
    - matches:
        - path:
            type: PathPrefix
            value: /green
      filters:
        - type: URLRewrite
          urlRewrite:
            path:
              type: ReplacePrefixMatch
              replacePrefixMatch: /
      backendRefs:
        - name: green-podinfo
          port: 9898
    - matches:
        - headers:
            - name: x-colour
              value: green
      backendRefs:
        - name: green-podinfo
          port: 9898
    - backendRefs:
        - name: blue-podinfo
          port: 9898
```

After:
```yaml
# ~/repos/personal/scratch/01/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: demo
  namespace: demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
  hostnames: [demo.kube.internal]
  rules:
    - matches:
        - path:
            type: PathPrefix
            value: /green
      filters:
        - type: URLRewrite
          urlRewrite:
            path:
              type: ReplacePrefixMatch
              replacePrefixMatch: /
      backendRefs:
        - name: green-podinfo
          port: 9898
    - matches:
        - headers:
            - name: x-colour
              value: green
      backendRefs:
        - name: green-podinfo
          port: 9898
    - backendRefs:
        - name: blue-podinfo
          port: 9898
          # ── new ──
          weight: 90
        - name: green-podinfo
          port: 9898
          weight: 10
          # ── end new ──
```

```bash
kubectl --context k3d-dev apply -f ~/repos/personal/scratch/01/route.yaml
for i in $(seq 50); do
  curl -s -H 'Host: demo.kube.internal' http://10.89.0.200/ | jq -r .message
done | sort | uniq -c
```

Expected: roughly 45 `blue` and 5 `green`.

## 6. Verify

When a `curl` surprises you, read the HTTPRoute's conditions under each
parent Gateway, and its rules:

```bash
kubectl --context k3d-dev -n demo describe httproute demo
kubectl --context k3d-dev -n demo get httproute demo -o yaml
```

Expected: `Accepted True` and `ResolvedRefs True` under parent `gateway/web`.

sofka / k9s: `:httproutes demo`, `d` for conditions, `y` for the YAML.
sofka also lists the matched paths in its `ROUTES` column.

In `hubble observe -f`, the requests' source shows as `(ingress)`: that's
Cilium's Envoy, not your machine.

## 7. Clean up

```bash
kubectl --context k3d-dev delete -f ~/repos/personal/scratch/01/route.yaml -f ~/repos/personal/scratch/01/gateway.yaml
helm --kube-context k3d-dev uninstall -n demo blue green
kubectl --context k3d-dev delete namespace demo
```

Keep `~/repos/personal/scratch/01/gateway.yaml`: it becomes Flux's first
object in refresher 2.

## 8. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `curl` gets a 404 | The HTTPRoute didn't attach, or `curl` sent no `Host` header, so no route matches | Send `-H 'Host: demo.kube.internal'`; read the route's status under each parent Gateway with `describe`. sofka's `X` doesn't read route status. |
| The wrong rule answers | Precedence isn't file order: the longest path match wins, then the rule with the most header matches | Make the matches exclusive; two rules matching one request is legal and confusing |
| `/green` returns 404 from podinfo | No `URLRewrite`, so podinfo gets `/green` | Keep the filter from step 5.4 |
| `kubectl --context k3d-dev get gatewayclasses` is empty | Cilium only enables Gateway API if its CRDs existed when the operator started | See the repo README's Troubleshooting table |

## 9. Exercises

1. Explain each condition on the HTTPRoute (`describe`, or `d`): `Accepted`
   and `ResolvedRefs`.
2. Break it on purpose: set the HTTPRoute's `parentRefs` namespace to
   `default`. `curl` gets a 404; find the reason in the route's status.
3. Change the Gateway's `allowedRoutes` to `from: Same`. Which status
   changes, the Gateway's or the HTTPRoute's?
4. Filter Hubble to one backend:
   `hubble observe -f --to-namespace demo --protocol http`.
5. Point a route in `demo` at a Service in another namespace. It fails with
   `RefNotPermitted` until a `ReferenceGrant` in the target namespace allows
   it.
6. Harder: add a `CiliumNetworkPolicy` that only allows traffic to
   `blue-podinfo` from its own namespace. The route now returns 503, and
   Hubble shows no drop. Allow `fromEntities: [ingress]` to fix it, and work
   out why a plain `NetworkPolicy` can't.

## 10. Summary

- Cilium is the CNI, the Service load balancer, the LoadBalancer IP pool and
  the Gateway API implementation.
- A Gateway owns the address and listeners; an HTTPRoute owns host, path,
  header and weight rules; both report attachment in `status`.
- Hubble shows each request's path through the datapath.
- [Refresher 2](02-flux.md) installs Flux and puts this Gateway in Git.

**Further reading**

- [Gateway API: HTTP routing guide](https://gateway-api.sigs.k8s.io/guides/http-routing/)
- [Cilium Gateway API support](https://docs.cilium.io/en/stable/network/servicemesh/gateway-api/gateway-api/)
- [Hubble observability](https://docs.cilium.io/en/stable/observability/hubble/)
