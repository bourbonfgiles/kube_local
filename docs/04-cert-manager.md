# 4. cert-manager and HTTPS

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

An HTTPS listener on the Gateway, a certificate for `*.kube.internal`
renewed automatically, plain HTTP redirected to HTTPS, and Zen showing a
padlock.

**One annotation on the Gateway, and every route gets HTTPS your browser trusts.**

**Why:** every UI from here on (Flux, Grafana, the shop) is served over
HTTPS from one wildcard certificate, signed by a CA your machine trusts.

![Gateway web annotated with the cluster issuer, cert-manager creates a Certificate, ClusterIssuer local-ca signs it, Secret wildcard-tls is served, Zen trusts it](images/04-cert-manager.svg)

## 1. Concepts

cert-manager is a controller that gets certificates and keeps them renewed.
A Certificate describes what you want; cert-manager asks an issuer to sign
it and stores the result in a Secret.

| Kind | Says |
| --- | --- |
| `ClusterIssuer` / `Issuer` | Who signs: a CA key pair, Let's Encrypt (ACME), Vault, AWS Private CA. Cluster-wide or one namespace. |
| `Certificate` | What you want: DNS names, lifetime, which issuer, which Secret to write. |
| `CertificateRequest` | One signing attempt. cert-manager makes these; read them when something fails. |
| Secret (`kubernetes.io/tls`) | The result: `tls.crt` and `tls.key`, renewed before expiry. |

With Gateway API support on, no Certificate needs writing: cert-manager
watches Gateways with a `cert-manager.io/cluster-issuer` annotation and
creates one per HTTPS listener with a `hostname`.

### A private CA

Public CAs won't issue for `.internal`, so this uses a private one. A CA is
a key pair your machine is told to trust. You make one with `openssl`;
cert-manager signs every certificate with it. The CA outlives cluster
rebuilds, so it's trusted once.

A plain CA can sign for any site, your bank's included, and your browser
would believe it. This one carries a **name constraint**: clients reject
anything it signs outside `.internal`, a top-level domain reserved for
private networks. Any local name works (`*.kube.internal`, a NAS at
`nas.internal`); no public site can.

| Extension | Value | Why |
| --- | --- | --- |
| `basicConstraints` | `critical,CA:TRUE,pathlen:0` | A CA, which signs certificates but no further CAs |
| `keyUsage` | `critical,keyCertSign,cRLSign` | Only for signing certificates |
| `nameConstraints` | `critical,permitted;DNS:internal` | Only names under `.internal` |
| `nameConstraints` | `excluded;IP:0.0.0.0/0.0.0.0,excluded;IP:::/::` | No IP addresses: a DNS-only constraint leaves IPs unrestricted |

mkcert, the usual tool for this, can't add name constraints.

> [!WARNING]
> Whoever holds the CA key can mint a certificate for any `.internal` name
> your machine will believe. Never put `ca-key.pem` in Git unencrypted.

## 2. On EKS

The same chart and values, with a ClusterIssuer for Let's Encrypt using
Route53 DNS-01 (authenticated with an IAM role), or AWS Private CA. Or skip
cert-manager and terminate TLS on the load balancer with ACM.

## 3. Prerequisites

![Prerequisites: Flux and ExternalDNS with names resolving (refresher 3); openssl, /usr/bin/trust, kubectl, helm, flux, curl, jq, Zen, sofka or k9s](images/04-prerequisites.svg)

From [refresher 3](03-external-dns.md); tools from [refresher 0](00-tools.md). Check names resolve:

```bash
dig +short podinfo.kube.internal
```

Expected: `10.89.0.200`.

### Make the CA, once

The CA lives in `~/.local/share/kube-local-ca`, outside the repo, readable
only by you. Ten years, a P-256 key, and the extensions from the table
above:

```bash
d=~/.local/share/kube-local-ca
mkdir -p -m 700 "$d"
openssl req -x509 -new -noenc -newkey ec -pkeyopt ec_paramgen_curve:P-256 \
  -keyout "$d/ca-key.pem" -out "$d/ca.pem" -days 3650 -subj "/CN=kube_local CA" \
  -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -addext "nameConstraints=critical,permitted;DNS:internal,excluded;IP:0.0.0.0/0.0.0.0,excluded;IP:::/::"
openssl x509 -in "$d/ca.pem" -noout -ext nameConstraints
```

**Example only: expected output**
```text
X509v3 Name Constraints: critical
    Permitted:
      DNS:internal
    Excluded:
      IP:0.0.0.0/0.0.0.0
      IP:0:0:0:0:0:0:0:0/0:0:0:0:0:0:0:0
```

[Refresher 5](05-sops.md) encrypts the key into Git and deletes this copy.

### Trust the CA, once per machine

![Three trust stores each need the CA: the system store at /etc/pki/ca-trust (step 1), Homebrew's bundle (step 2) and Zen's profile (steps 3 to 5)](images/04-trust-stores.svg)

1. Add the CA to the system store: copy it into the anchors folder, then
   `update-ca-trust` regenerates the bundles every tool reads. Both need
   sudo:
   ```bash
   sudo cp ~/.local/share/kube-local-ca/ca.pem /etc/pki/ca-trust/source/anchors/kube-local-ca.pem
   sudo update-ca-trust
   /usr/bin/trust list | grep -A2 'kube_local CA'
   ```
2. Brew's bundle copies the system store only when it's installed, so
   rebuild it:
   ```bash
   brew postinstall ca-certificates
   ```
3. Zen is a Flatpak that can only see `~/Downloads`:
   ```bash
   cp ~/.local/share/kube-local-ca/ca.pem ~/Downloads/kube-local-ca.pem
   ```
4. In Zen: `about:preferences#privacy` > Certificates > View Certificates >
   Authorities > Import. Tick "Trust this CA to identify websites". Do each
   Zen profile you use.
5. Remove the copy:
   ```bash
   rm ~/Downloads/kube-local-ca.pem
   ```

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Flux does the same from Git below.

By hand, cert-manager is one `helm` command, then a ClusterIssuer applied
once the chart's CRDs exist:

**Example only: don't run it**
```bash
helm --kube-context k3d-dev upgrade --install cert-manager oci://quay.io/jetstack/charts/cert-manager \
  --version v1.21.2 -n cert-manager --create-namespace -f values-base.yaml
kubectl --context k3d-dev apply -f cluster-issuer.yaml
```

That ordering, chart before issuer, is what Flux needs a separate layer for.

## 5. Configure

| Kind | Name | File |
| --- | --- | --- |
| Namespace | `cert-manager` | `infrastructure/base/cert-manager/namespace.yaml` |
| OCIRepository | `cert-manager` | `infrastructure/base/cert-manager/source.yaml` |
| HelmRelease | `cert-manager` | `infrastructure/base/cert-manager/release.yaml` |
| ConfigMap | `cert-manager-values-base` | `infrastructure/base/cert-manager/values.yaml` |
| Secret | `local-ca` | By hand; [refresher 5](05-sops.md) puts it in Git encrypted |
| Kustomization | `infra-dev-config` | `clusters/dev/infrastructure.yaml` |
| Variable `CLUSTER_ISSUER` | on `infra-base` | `clusters/dev/infrastructure.yaml` |
| ClusterIssuer | `local-ca` | `infrastructure/dev-config/cert-manager/cluster-issuer.yaml` |
| Gateway, extended | `gateway/web` | `infrastructure/base/gateway/gateway.yaml` |
| HTTPRoute | `gateway/https-redirect` | `infrastructure/base/gateway/redirect.yaml` |
| HTTPRoute, changed | `podinfo/podinfo` | `apps/base/podinfo/route.yaml` |

### 5.1 The chart, first

**Problem:** the CA Secret in 5.2 needs the `cert-manager` namespace, and
the ClusterIssuer in 5.4 needs the chart's CRDs.

**Change:** the chart, committed on its own. Nothing about it is
k3d-specific, so it's all in `base/` and the HelmRelease reads only the base
ConfigMap.

```bash
mkdir -p infrastructure/base/cert-manager
```

**Write `infrastructure/base/cert-manager/namespace.yaml`**
```yaml
# infrastructure/base/cert-manager/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: cert-manager
```

**Write `infrastructure/base/cert-manager/source.yaml`**
```yaml
# infrastructure/base/cert-manager/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: OCIRepository
metadata:
  name: cert-manager
  namespace: cert-manager
spec:
  interval: 1h
  url: oci://quay.io/jetstack/charts/cert-manager
  ref:
    tag: v1.21.2
  layerSelector:
    mediaType: application/vnd.cncf.helm.chart.content.v1.tar+gzip
    operation: copy
```

**Write `infrastructure/base/cert-manager/release.yaml`**
```yaml
# infrastructure/base/cert-manager/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: cert-manager
  namespace: cert-manager
spec:
  interval: 10m
  chartRef:
    kind: OCIRepository
    name: cert-manager
  valuesFrom:
    - kind: ConfigMap
      name: cert-manager-values-base
```

**Write `infrastructure/base/cert-manager/values.yaml`**
```yaml
# infrastructure/base/cert-manager/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: cert-manager-values-base
  namespace: cert-manager
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    crds:
      enabled: true
    config:
      apiVersion: controller.config.cert-manager.io/v1alpha1
      kind: ControllerConfiguration
      enableGatewayAPI: true
```

| Value | Why |
| --- | --- |
| `crds.enabled` | The chart installs and upgrades cert-manager's CRDs |
| `config.enableGatewayAPI` | cert-manager watches Gateways; without it, no Certificate and no error |

```bash
git add infrastructure/
git commit -m "cert-manager with Flux"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get helmreleases -n cert-manager -w
```

### 5.2 The CA Secret

**Problem:** the CA key can't go in Git in plain text until
[refresher 5](05-sops.md) encrypts it.

**Change:** a TLS Secret from the CA, by hand, in the namespace Git just
made.

```bash
kubectl --context k3d-dev -n cert-manager create secret tls local-ca \
  --cert=$HOME/.local/share/kube-local-ca/ca.pem --key=$HOME/.local/share/kube-local-ca/ca-key.pem
```

### 5.3 A layer for objects that need a chart's CRDs

**Problem:** the ClusterIssuer kind only exists once the chart is installed.
In `infra-dev` it would fail, and block the ConfigMaps other charts wait
for. And the issuer is this cluster's (EKS would use ACME), but the Gateway
that names it is in base.

**Change:** a third Kustomization, `infra-dev-config`, after `infra-dev`;
and a variable `CLUSTER_ISSUER` on `infra-base` for the Gateway.

**Replace `clusters/dev/infrastructure.yaml`**

Before:
```yaml
# clusters/dev/infrastructure.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra-base
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./infrastructure/base
  prune: true
  postBuild:
    substitute:
      CLUSTER_NAME: dev
      CLUSTER_DOMAIN: kube.internal
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra-dev
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  dependsOn:
    - name: infra-base
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./infrastructure/dev
  prune: true
  postBuild:
    substituteFrom:
      - kind: ConfigMap
        name: cluster-vars
```

After:
```yaml
# clusters/dev/infrastructure.yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra-base
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./infrastructure/base
  prune: true
  postBuild:
    substitute:
      CLUSTER_NAME: dev
      CLUSTER_DOMAIN: kube.internal
      # ── new ──
      CLUSTER_ISSUER: local-ca
      # ── end new ──
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra-dev
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  dependsOn:
    - name: infra-base
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./infrastructure/dev
  prune: true
  postBuild:
    substituteFrom:
      - kind: ConfigMap
        name: cluster-vars
# ── new ──
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra-dev-config
  namespace: flux-system
spec:
  interval: 10m
  retryInterval: 1m
  dependsOn:
    - name: infra-dev
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./infrastructure/dev-config
  prune: true
# ── end new ──
```

### 5.4 The ClusterIssuer

**Change:** a CA issuer named `local-ca`. A ClusterIssuer reads its Secret
from cert-manager's own namespace, so `spec.ca.secretName` is the Secret
from 5.2.

```bash
mkdir -p infrastructure/dev-config/cert-manager
```

**Write `infrastructure/dev-config/cert-manager/cluster-issuer.yaml`**
```yaml
# infrastructure/dev-config/cert-manager/cluster-issuer.yaml
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: local-ca
spec:
  ca:
    secretName: local-ca
```

### 5.5 HTTPS on the Gateway

**Change:** the issuer annotation and an `https` listener. It stays in base:
every cluster has an HTTPS Gateway. The hostname and issuer are the
cluster's, so they're variables.

**Replace `infrastructure/base/gateway/gateway.yaml`**

Before:
```yaml
# infrastructure/base/gateway/gateway.yaml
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

After:
```yaml
# infrastructure/base/gateway/gateway.yaml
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
  # ── new ──
  annotations:
    cert-manager.io/cluster-issuer: ${CLUSTER_ISSUER}
  # ── end new ──
spec:
  gatewayClassName: cilium
  listeners:
    - name: http
      protocol: HTTP
      port: 80
      allowedRoutes:
        namespaces:
          from: All
    # ── new ──
    - name: https
      protocol: HTTPS
      port: 443
      hostname: "*.${CLUSTER_DOMAIN}"
      allowedRoutes:
        namespaces:
          from: All
      tls:
        mode: Terminate
        certificateRefs:
          - name: wildcard-tls
    # ── end new ──
```

| Field | Why |
| --- | --- |
| `metadata.annotations` `cert-manager.io/cluster-issuer` | cert-manager creates a Certificate for this Gateway, signed by this issuer |
| `listeners[https].hostname` | The Certificate's DNS name; cert-manager ignores listeners without one |
| `tls.certificateRefs` `wildcard-tls` | The Secret cert-manager writes; it doesn't exist until then |

### 5.6 Redirect HTTP to HTTPS

**Problem:** the `http` listener still serves every route in plain text.

**Change:** one HTTPRoute on `http` for `*.${CLUSTER_DOMAIN}` that answers
everything with a `301` to HTTPS. A route without `sectionName` attaches to
both listeners, and its exact hostname beats the redirect's wildcard on
`http`. So every app route pins `sectionName: https`, here and in every
later refresher.

**Write `infrastructure/base/gateway/redirect.yaml`**
```yaml
# infrastructure/base/gateway/redirect.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: https-redirect
  namespace: gateway
spec:
  parentRefs:
    - name: web
      sectionName: http
  hostnames: ["*.${CLUSTER_DOMAIN}"]
  rules:
    - filters:
        - type: RequestRedirect
          requestRedirect:
            scheme: https
            statusCode: 301
```

**Replace `apps/base/podinfo/route.yaml`**

Before:
```yaml
# apps/base/podinfo/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: podinfo
  namespace: podinfo
spec:
  parentRefs:
    - name: web
      namespace: gateway
  hostnames: ["podinfo.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: podinfo
          port: 9898
```

After:
```yaml
# apps/base/podinfo/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: podinfo
  namespace: podinfo
spec:
  parentRefs:
    - name: web
      namespace: gateway
      # ── new ──
      sectionName: https
      # ── end new ──
  hostnames: ["podinfo.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: podinfo
          port: 9898
```

## 6. Deploy

```bash
git add clusters/ infrastructure/ apps/base/podinfo/route.yaml
git commit -m "HTTPS on the Gateway, HTTP redirects"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get certificates -n gateway -w
```

Expected: Certificate `wildcard-tls` goes `READY True` once
`infra-dev-config` has applied the ClusterIssuer.

## 7. Verify

```bash
kubectl --context k3d-dev get clusterissuers
curl -s https://podinfo.kube.internal/ | jq .message
curl -sI http://podinfo.kube.internal/ | head -3
kubectl --context k3d-dev -n gateway get secret wildcard-tls -o jsonpath='{.data.tls\.crt}' \
  | base64 -d | openssl x509 -noout -issuer
```

Expected:

- ClusterIssuer `local-ca` `READY True`.
- `"k3d"` over HTTPS, with no certificate error.
- `301` with `location: https://podinfo.kube.internal/`.
- `issuer=CN=kube_local CA`.

Then open <https://podinfo.kube.internal/> in Zen: a padlock.

sofka / k9s: `:clusterissuers`, then `:certificates gateway`.

## 8. Experiment: a throwaway Certificate

A Certificate in Git like everything else, removed at the end. It needs
cert-manager's CRDs, so it goes in `infra-dev-config`.

**Write `infrastructure/dev-config/cert-manager/test-certificate.yaml`**
```yaml
# infrastructure/dev-config/cert-manager/test-certificate.yaml
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: test
  namespace: default
spec:
  secretName: test-tls
  dnsNames: [test.kube.internal]
  duration: 24h
  renewBefore: 1h
  issuerRef:
    kind: ClusterIssuer
    name: local-ca
```

```bash
git add infrastructure/dev-config/cert-manager/test-certificate.yaml
git commit -m "cert-manager: test certificate"
git push
flux --context k3d-dev reconcile kustomization infra-dev-config --with-source
kubectl --context k3d-dev -n default get secret test-tls -o jsonpath='{.data.tls\.crt}' \
  | base64 -d | openssl x509 -noout -subject -issuer -dates -ext subjectAltName
```

sofka / k9s: `:secrets default`, `x` on `test-tls`

Each row is one commit, then its revert. Try any you like.

| Change to the test Certificate | Result |
| --- | --- |
| `dnsNames: [test.kube.internal, a.kube.internal]` | Reissued. `openssl x509 -noout -ext subjectAltName` on `tls.crt` shows both. |
| `issuerRef.name: nope` | kustomize-controller applies it and reports Ready; cert-manager waits, and `describe certificate test` says the issuer isn't found. The Kustomization's Ready says nothing about the Certificate's. |
| `duration: 1h`, `renewBefore: 59m` | A new CertificateRequest every minute or so. |
| `kubectl --context k3d-dev -n default delete secret test-tls`, no commit | cert-manager issues it again: it owns the Secret, Flux doesn't. |
| `dnsNames: [test.example.com]` | cert-manager signs it anyway: the constraint binds clients, not the signer. `openssl verify -CAfile ~/.local/share/kube-local-ca/ca.pem` on `tls.crt` says `permitted subtree violation`. |

Remove it:

```bash
git rm infrastructure/dev-config/cert-manager/test-certificate.yaml
git commit -m "cert-manager: drop the test certificate"
git push
flux --context k3d-dev reconcile kustomization infra-dev-config --with-source
kubectl --context k3d-dev -n default get certificates
kubectl --context k3d-dev -n default delete secret test-tls
```

`prune` deletes the Certificate. cert-manager leaves the Secret it issued
behind, so that one is deleted by hand.

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Brew's `curl` fails with "unable to get local issuer certificate"; `/usr/bin/curl` works | Brew's CA bundle predates the CA in the system store | `brew postinstall ca-certificates` |
| `curl`: "permitted subtree violation" or "excluded subtree violation"; Zen: `SEC_ERROR_CERT_NOT_IN_NAME_SPACE` | The name isn't under `.internal`, or it's an IP: the CA's name constraint | Use a `.internal` name |
| Zen: "Hmm. We're having trouble finding that site", while `curl` works | DNS over HTTPS sends `kube.internal` to a public resolver | Add `kube.internal` under DNS over HTTPS > Manage Exceptions |
| Zen: "Unable to connect", while `curl` works | A VPN or proxy extension | Add `kube.internal` to its bypass / split-tunnelling list |
| No Certificate for the Gateway, and no error | The listener has no `hostname`, or `enableGatewayAPI` is missing from cert-manager's config | Check both |
| Zen rejects the certificate for `kube.internal` or `a.b.kube.internal` | `*.kube.internal` covers one level only | A second HTTPS listener for the deeper wildcard |
| Plain `http://` still answers `200` | The app's HTTPRoute has no `sectionName`, so its exact hostname wins on `http` | Pin `sectionName: https` |
| Routes drop for a moment | Moving the Gateway between layers deletes and recreates it | Fine here; avoid it on a real cluster |

## 10. Exercises

1. Rebuild the cluster and bring HTTPS back without trusting anything again.
2. Harder: give a route the hostname `a.b.kube.internal`. Work out why Zen
   rejects the certificate, then fix it with a second HTTPS listener for
   `*.b.kube.internal`.

## 11. Summary

- The Gateway's annotation and `https` listener make cert-manager issue
  `wildcard-tls`, signed by ClusterIssuer `local-ca`.
- The CA is your own, made with `openssl` and limited to `.internal`,
  trusted once per machine in three stores.
- `infra-dev-config` holds objects whose CRDs come from a chart.
- Every app HTTPRoute pins `sectionName: https`; plain HTTP redirects.
- [Refresher 5](05-sops.md) moves the two hand-made Secrets into Git,
  encrypted.

**Further reading**

- [cert-manager Gateway API support](https://cert-manager.io/docs/usage/gateway/)
- [cert-manager CA issuer](https://cert-manager.io/docs/configuration/ca/)
- [OpenSSL's name constraints syntax](https://docs.openssl.org/master/man5/x509v3_config/#name-constraints)
- [RFC 5280: how clients apply name constraints](https://datatracker.ietf.org/doc/html/rfc5280#section-4.2.1.10)
- [Fedora shared system certificates](https://docs.fedoraproject.org/en-US/quick-docs/using-shared-system-certificates/)
