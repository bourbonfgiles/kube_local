# 3. ExternalDNS

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

Every HTTPRoute's hostname resolving from your machine within a minute, with
no DNS edits by hand.

**Why:** every later lesson exposes a UI or app at `<name>.kube.internal`.
ExternalDNS creates those records from the routes themselves, the same way it
manages Route53 on EKS.

```mermaid
flowchart LR
  route["HTTPRoute<br/>podinfo.kube.internal"] --> gw["Gateway web<br/>status address 10.89.0.200"]
  gw --> ed["ExternalDNS<br/>source: gateway-httproute"]
  ed -->|"RFC2136 update,<br/>signed with TSIG key"| bind["BIND<br/>kube.internal on 10.89.0.250"]
  host["Your machine<br/>os_build DNS rule"] -->|"*.kube.internal ?"| bind
```

## 1. Concepts

ExternalDNS is a controller that turns Kubernetes objects into DNS records.
It reads hostnames from its **sources**, works out the address each should
point at, and writes the difference to a DNS **provider**.

| Term | Means |
| --- | --- |
| Source | Where names come from: here HTTPRoutes, GRPCRoutes and Services. For a route, the address comes from its parent Gateway's `status.addresses`, not the route. |
| Provider | Where records go. Route53 on AWS; here BIND, spoken to over RFC2136 (standard dynamic DNS updates). |
| TSIG | A shared secret that signs each update, so BIND only accepts changes from ExternalDNS. `bootstrap.sh` made one in Secret `dns/externaldns-tsig`. |
| Registry | A TXT record next to each A record, naming the owner (`txtOwnerId`), so ExternalDNS never deletes records it didn't create. |
| Policy | `sync` creates and deletes; `upsert-only` never deletes. |
| AXFR | A zone transfer: how ExternalDNS lists BIND's existing records, which it needs before it can delete any. |

BIND here is the local stand-in for a Route53 hosted zone. It starts empty.

## 2. On EKS

The same chart, writing to a Route53 hosted zone instead of BIND. What
changes is the provider and how ExternalDNS authenticates: an IAM role
instead of a TSIG key, so there's no Secret in the cluster at all.

Only one file differs between the two clusters. `release.yaml` reads two
ConfigMaps, and the second one's name ends in `${CLUSTER_NAME}`, which
kustomize-controller fills in from the cluster's own
`clusters/<name>/infrastructure.yaml` ([lesson
2](02-flux.md#cluster-variables)):

| File | Here (`dev`) | On EKS (`eks`) |
| --- | --- | --- |
| `clusters/<name>/infrastructure.yaml` | `CLUSTER_NAME: dev` | `CLUSTER_NAME: eks` |
| `infrastructure/base/external-dns/release.yaml` | The same file: chart, version, `valuesFrom` | The same file |
| `infrastructure/base/external-dns/values.yaml` | The same file: sources, policy, registry | The same file |
| `infrastructure/<name>/external-dns/values.yaml` | `provider: rfc2136`, BIND's address, the TSIG key name and algorithm | `provider: aws`, the zone type, the IAM role |
| Credentials | Secret `externaldns-tsig`, made by hand below | None in the cluster: an IAM role |
| `txtOwnerId` | `k3d-dev` | Unique per cluster, so two clusters sharing a zone never delete each other's records |

**Example only: `infrastructure/eks/external-dns/values.yaml`**
```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: external-dns-values-eks
  namespace: external-dns
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    provider:
      name: aws
    txtOwnerId: eks-prod
    domainFilters: [example.com]
    extraArgs:
      - --aws-zone-type=public
    # IRSA: the pod assumes this role. With Pod Identity, leave this out and
    # associate the role with the external-dns service account in AWS instead.
    serviceAccount:
      annotations:
        eks.amazonaws.com/role-arn: arn:aws:iam::111122223333:role/external-dns
```

The role needs `route53:ChangeResourceRecordSets` on the hosted zone, and
`route53:ListHostedZones`, `route53:ListResourceRecordSets` and
`route53:ListTagsForResources`. The listing permissions do the job that
`--rfc2136-axfr` does here: without them ExternalDNS can't list the records
or the TXT records that mark which ones it created, so it never deletes any.

## 3. Prerequisites

**In the cluster**

| Needs | From | Check |
| --- | --- | --- |
| Flux syncing this repo and owning Cilium | [Lesson 2](02-flux.md) | `kubectl --context k3d-dev get kustomizations -n flux-system` all Ready |
| podinfo answering on `podinfo.kube.internal` through the Gateway | [Lesson 2](02-flux.md) | `curl -s -H 'Host: podinfo.kube.internal' http://10.89.0.200/` |
| BIND answering | `bootstrap.sh` | `dig @10.89.0.250 ns.kube.internal` returns `10.89.0.250` |

**On your machine:** `kubectl`, `helm`, `flux`, `dig`, `curl`, `jq`, and
`sofka` or `k9s` ([lesson 0](00-tools.md)). The host resolves
`kube.internal` through the os_build image's `kube-internal-dns` unit:
`resolvectl status k3d0` should list `10.89.0.250`.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Flux does the same from Git below.

By hand, ExternalDNS is one `helm` command with a base and a dev values
file:

**Example only: don't run it**
```bash
helm --kube-context k3d-dev upgrade --install external-dns external-dns \
  --repo https://kubernetes-sigs.github.io/external-dns/ --version 1.23.0 \
  -n external-dns --create-namespace -f values-base.yaml -f values-dev.yaml
```

Each values file becomes a ConfigMap below, unchanged, under
`data.values.yaml`. `helm show values external-dns --repo
https://kubernetes-sigs.github.io/external-dns/ --version 1.23.0` lists every
key.

## 5. Configure

| Kind | Name | File |
| --- | --- | --- |
| Namespace | `external-dns` | `infrastructure/base/external-dns/namespace.yaml` |
| Secret | `externaldns-tsig` | By hand; [lesson 5](05-sops.md) puts it in Git encrypted |
| HelmRepository | `external-dns` | `infrastructure/base/external-dns/source.yaml` |
| HelmRelease | `external-dns` | `infrastructure/base/external-dns/release.yaml` |
| ConfigMap | `external-dns-values-base` | `infrastructure/base/external-dns/values.yaml` |
| ConfigMap | `external-dns-values-dev` | `infrastructure/dev/external-dns/values.yaml` |

### 5.1 The namespace, first

**Problem:** the Secret in 5.2 needs a namespace, and the namespace comes
from Git like everything else.

**Change:** commit the Namespace on its own, before the rest.

```bash
mkdir -p infrastructure/base/external-dns infrastructure/dev/external-dns
```

**Write `infrastructure/base/external-dns/namespace.yaml`**
```yaml
# infrastructure/base/external-dns/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: external-dns
```

```bash
git add infrastructure/base/external-dns/namespace.yaml
git commit -m "ExternalDNS namespace"
git push
flux --context k3d-dev reconcile kustomization infra-base --with-source
kubectl --context k3d-dev get namespace external-dns
```

sofka / k9s: `:namespaces`

### 5.2 The TSIG Secret

**Problem:** ExternalDNS needs the same key BIND has, and a Secret can't go
in Git in plain text until [lesson 5](05-sops.md) encrypts it.

**Change:** copy the key from BIND's namespace by hand.

```bash
kubectl --context k3d-dev -n external-dns create secret generic externaldns-tsig \
  --from-literal=secret="$(kubectl --context k3d-dev -n dns get secret externaldns-tsig \
    -o jsonpath='{.data.secret}' | base64 -d)"
kubectl --context k3d-dev -n external-dns get secret externaldns-tsig \
  -o jsonpath='{.data.secret}' | base64 -d
```

Expected: the last command prints the same key BIND has.

sofka / k9s: `:secrets external-dns`, `x` to decode

### 5.3 The chart source and release

**Change:** a HelmRepository and a HelmRelease. This chart comes from a
classic Helm repository, so the HelmRelease uses `spec.chart.spec` with a
HelmRepository, where podinfo used `spec.chartRef` with an OCIRepository.

**Write `infrastructure/base/external-dns/source.yaml`**
```yaml
# infrastructure/base/external-dns/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: external-dns
  namespace: external-dns
spec:
  interval: 1h
  url: https://kubernetes-sigs.github.io/external-dns/
```

`spec.valuesFrom` is the `-f` list from the `helm` command: the base
ConfigMap first, then the cluster's, and later keys win. `${CLUSTER_NAME}`
is `dev` here, so it reads `external-dns-values-dev`.

**Write `infrastructure/base/external-dns/release.yaml`**
```yaml
# infrastructure/base/external-dns/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: external-dns
  namespace: external-dns
spec:
  interval: 10m
  chart:
    spec:
      chart: external-dns
      version: 1.23.0
      sourceRef:
        kind: HelmRepository
        name: external-dns
  valuesFrom:
    - kind: ConfigMap
      name: external-dns-values-base
    - kind: ConfigMap
      name: external-dns-values-${CLUSTER_NAME}
```

### 5.4 The values

**Change:** base values that don't depend on the provider, and dev values
that point at BIND.

**Write `infrastructure/base/external-dns/values.yaml`**
```yaml
# infrastructure/base/external-dns/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: external-dns-values-base
  namespace: external-dns
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    sources: [service, gateway-httproute, gateway-grpcroute]
    policy: sync
    registry: txt
```

**Write `infrastructure/dev/external-dns/values.yaml`**
```yaml
# infrastructure/dev/external-dns/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: external-dns-values-dev
  namespace: external-dns
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    provider:
      name: rfc2136
    txtOwnerId: k3d-dev
    domainFilters: [kube.internal]
    extraArgs:
      - --rfc2136-host=bind.dns.svc.cluster.local.
      - --rfc2136-port=53
      - --rfc2136-zone=kube.internal
      - --rfc2136-tsig-keyname=externaldns
      - --rfc2136-tsig-secret-alg=hmac-sha256
      - --rfc2136-axfr
    env:
      - name: EXTERNAL_DNS_RFC2136_TSIG_SECRET
        valueFrom:
          secretKeyRef:
            name: externaldns-tsig
            key: secret
```

| Value | Why |
| --- | --- |
| `sources` | HTTPRoutes and GRPCRoutes for every app; Services for `type: LoadBalancer` with a hostname annotation |
| `txtOwnerId` | Written into each TXT ownership record |
| `domainFilters` | Only names under `kube.internal` are managed |
| `--rfc2136-host=...local.` | BIND's Service. The trailing dot makes it absolute, so the pod's DNS search list is skipped. |
| `--rfc2136-axfr` | Lists the zone, so `sync` can delete records |
| `env` `EXTERNAL_DNS_RFC2136_TSIG_SECRET` | The key from 5.2, kept out of the ConfigMap |

Kustomization `infra-dev`, from lesson 2, applies `infrastructure/dev/`
after `infra-base`, so the namespace and HelmRelease exist before the dev
ConfigMap lands.

## 6. Deploy

```bash
git add infrastructure/
git commit -m "ExternalDNS with Flux"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get helmreleases -n external-dns -w
```

Expected: the HelmRelease reports `external-dns-values-dev` missing until
`infra-dev` has applied it, then installs.

sofka / k9s: `:helmreleases external-dns`

## 7. Verify

### ExternalDNS's logs

```bash
kubectl --context k3d-dev -n external-dns logs deploy/external-dns -f
```

Expected: `Adding RR` lines. For only the failures, pipe through
`grep -iE 'error|warn'`.

sofka / k9s: `:pods external-dns`, `l`. Only the failures: sofka `ctrl-z`
in the logs view; k9s `/error`.

### The records

```bash
dig +short @10.89.0.250 podinfo.kube.internal
dig @10.89.0.250 -t TXT podinfo.kube.internal
curl -s http://podinfo.kube.internal/ | jq .message
```

Expected: `10.89.0.200`; a TXT ownership record naming `k3d-dev`; and
`"k3d"`, now with no `Host` header or IP address.

## 8. Experiment

Each row is one commit, then its revert. Try any you like.

| Change | File | Result |
| --- | --- | --- |
| Add `"hello.${CLUSTER_DOMAIN}"` to `hostnames` | `apps/base/podinfo/route.yaml` | An A record and a TXT ownership record within ExternalDNS's 1m interval. Take it off again and both go. |
| `policy: upsert-only` | `infrastructure/base/external-dns/values.yaml` | Creates and updates, never deletes: a hostname taken off a route keeps its record. Push the policy before the route change, or the delete happens first. |
| Drop `--rfc2136-axfr` | `infrastructure/dev/external-dns/values.yaml` | ExternalDNS can't list the zone, so it can't work out what to delete; its logs say so. |

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `NOTAUTH` or `REFUSED` in ExternalDNS's logs | Wrong TSIG key name, algorithm or zone. BIND's errors appear only there. | Compare `--rfc2136-tsig-*` and `--rfc2136-zone` with BIND's config; check the Secret matches `dns/externaldns-tsig` |
| Lookups of BIND are slow or fail | `--rfc2136-host` has no trailing dot, so the pod's search list is tried first | Keep `bind.dns.svc.cluster.local.` |
| Records are never deleted | `--rfc2136-axfr` is missing, or `policy: upsert-only` | Restore the flag; `policy: sync` |
| A route has no record | Its parent Gateway has no address | `kubectl --context k3d-dev get gateways -A` should show `10.89.0.200` |
| `dig @10.89.0.250` works but `curl` doesn't | The host side: names resolve only through the os_build DNS unit | `systemctl status kube-internal-dns` |

> [!TIP]
> A sofka extra ([lesson 0](00-tools.md)): `ctrl-z` in the logs view hides
> everything but warnings and errors.

## 10. Exercises

1. In Git, a Service of `type: LoadBalancer` with the annotation
   `external-dns.alpha.kubernetes.io/hostname: lb.kube.internal`. Cilium
   gives it an address from the pool; ExternalDNS names it.
2. Restart BIND (`kubectl --context k3d-dev -n dns rollout restart
   deploy/bind`, or `r` on it in `:deploy dns`). The zone lives in an
   `emptyDir`, so records vanish. Time how long until ExternalDNS puts them
   back.
3. Harder: a second ExternalDNS HelmRelease in Git, in its own namespace,
   with `txtOwnerId: other`. Work out from the TXT records why neither
   deletes the other's records, and what happens when both claim the same
   name.

## 11. Summary

- ExternalDNS reads hostnames from routes and Services, and their addresses
  from Gateway status.
- It writes them to BIND over RFC2136, signed with a TSIG key, and marks
  each with a TXT ownership record.
- The TSIG Secret is the one object made by hand, until lesson 5.
- [Lesson 4](04-cert-manager.md) adds HTTPS to these hostnames.

**Further reading**

- [ExternalDNS RFC2136 tutorial](https://kubernetes-sigs.github.io/external-dns/latest/docs/tutorials/rfc2136/)
- [ExternalDNS on AWS](https://kubernetes-sigs.github.io/external-dns/latest/docs/tutorials/aws/)
- [ExternalDNS Gateway API sources](https://kubernetes-sigs.github.io/external-dns/latest/docs/sources/gateway-api/)
