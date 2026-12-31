# 11. OpenTelemetry Demo (microservices)

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

A 20-service shop at `otel.kube.internal`, every request traceable from the
browser through gRPC calls and a Kafka hop, and the same calls visible in
Hubble.

**Twenty services, every request traced: microservices you can see.**

**Why:** a realistic microservices estate with telemetry everywhere, to
deploy and take apart. Refreshers 13 and 16 scale and break it.

![The shop by layer: edge (Gateway web, frontend-proxy), UIs, about 20 services, Kafka with accounting and fraud-detection, and telemetry (collector, Jaeger, Prometheus, Grafana, OpenSearch)](images/11-otel-demo.svg)

## 1. Concepts

The OpenTelemetry community's demo shop. One Helm chart installs:

| Part | What |
| --- | --- |
| Services | About 20, in a dozen languages: frontend, cart, checkout, payment, shipping, currency, recommendation, ad, email, quote, accounting, fraud-detection... |
| Protocols | HTTP and gRPC between services; Kafka topic `orders` from checkout to `accounting` and `fraud-detection` |
| `frontend-proxy` | Envoy in front of everything on port 8080, serving the shop and every UI under one hostname |
| `load-generator` | Locust, simulating shoppers |
| `flagd` | Feature flags that inject faults on demand |
| Telemetry | An OpenTelemetry Collector receiving traces, metrics and logs, with bundled Jaeger, Prometheus, Grafana and OpenSearch |

Every service sends **traces** to the collector over OTLP. A trace follows
one request across every service it touches; each hop is a **span**.

## 2. On EKS

Any microservices estate, with the collector sending to AWS X-Ray, Amazon
Managed Prometheus or a vendor backend instead of the bundled Jaeger and
Prometheus.

## 3. Prerequisites

![Prerequisites: Flux, the HTTPS Gateway and ExternalDNS (refreshers 2 to 4), about 6 GB of free memory; kubectl, helm, flux, hubble, curl, openssl, sofka or k9s](images/11-prerequisites.svg)

From [refresher 2](02-flux.md) to [refresher 4](04-cert-manager.md); tools from [refresher 0](00-tools.md). Check the memory:

```bash
kubectl --context k3d-dev top nodes
```

Expected: about 6 GB free across the workers.

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Flux does the same from Git below.

By hand, the demo is one `helm` command with the chart's defaults, and a
route applied next to it:

**Example only: don't run it**
```bash
helm --kube-context k3d-dev upgrade --install otel-demo opentelemetry-demo \
  --repo https://open-telemetry.github.io/opentelemetry-helm-charts --version 0.42.4 \
  -n otel-demo --create-namespace
kubectl --context k3d-dev apply -f route.yaml
```

## 5. Configure

| Kind | Name | File |
| --- | --- | --- |
| Namespace | `otel-demo` | `apps/base/otel-demo/namespace.yaml` |
| HelmRepository | `open-telemetry` | `apps/base/otel-demo/source.yaml` |
| HelmRelease | `otel-demo` | `apps/base/otel-demo/release.yaml` |
| ConfigMap | `otel-demo-values-base` | `apps/base/otel-demo/values.yaml` |
| ConfigMap | `otel-demo-values-dev` | `apps/dev/otel-demo/values.yaml` |
| HTTPRoute | `otel` | `apps/base/otel-demo/route.yaml` |
| Alert, changed | `flux-system/discord` | `infrastructure/dev-config/flux/notifications.yaml`: adds `otel-demo` |

### 5.1 The chart

**Change:** the chart with its defaults. Values kept anywhere (components
off, resources) go in base; hostnames, root URLs and load in dev. Base starts
with Kafka's partition count, dev empty.

```bash
mkdir -p apps/base/otel-demo apps/dev/otel-demo
```

**Write `apps/base/otel-demo/namespace.yaml`**
```yaml
# apps/base/otel-demo/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: otel-demo
```

**Write `apps/base/otel-demo/source.yaml`**
```yaml
# apps/base/otel-demo/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: open-telemetry
  namespace: otel-demo
spec:
  interval: 1h
  url: https://open-telemetry.github.io/opentelemetry-helm-charts
```

**Write `apps/base/otel-demo/release.yaml`**
```yaml
# apps/base/otel-demo/release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: otel-demo
  namespace: otel-demo
spec:
  interval: 10m
  chart:
    spec:
      chart: opentelemetry-demo
      version: 0.42.4
      sourceRef:
        kind: HelmRepository
        name: open-telemetry
  valuesFrom:
    - kind: ConfigMap
      name: otel-demo-values-base
    - kind: ConfigMap
      name: otel-demo-values-${CLUSTER_NAME}
```

**Write `apps/base/otel-demo/values.yaml`**
```yaml
# apps/base/otel-demo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: otel-demo-values-base
  namespace: otel-demo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: |
    components:
      kafka:
        envOverrides:
          - name: KAFKA_NUM_PARTITIONS
            value: "3"
```

| Value | Why |
| --- | --- |
| `KAFKA_NUM_PARTITIONS` | New topics get 3 partitions, not Kafka's 1. A consumer group can't use more consumers than partitions, so [refresher 13](13-keda.md) needs them to scale |

**Write `apps/dev/otel-demo/values.yaml`**
```yaml
# apps/dev/otel-demo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: otel-demo-values-dev
  namespace: otel-demo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: "{}"
```

### 5.2 The route

**Change:** one HTTPRoute to `frontend-proxy`, which serves the shop and
every UI under one hostname.

**Write `apps/base/otel-demo/route.yaml`**
```yaml
# apps/base/otel-demo/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: otel
  namespace: otel-demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: https
  hostnames: ["otel.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: frontend-proxy
          port: 8080
```

### 5.3 Failures in `otel-demo` to Discord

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
    - { kind: HelmRelease, name: "*", namespace: cert-manager }
    - { kind: OCIRepository, name: "*", namespace: cert-manager }
    - { kind: HelmRelease, name: "*", namespace: external-dns }
    - { kind: HelmRepository, name: "*", namespace: external-dns }
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
    - { kind: HelmRelease, name: "*", namespace: flagger-system }
    - { kind: HelmRepository, name: "*", namespace: flagger-system }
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
    - { kind: HelmRelease, name: "*", namespace: monitoring }
    - { kind: HelmRepository, name: "*", namespace: monitoring }
    - { kind: HelmRelease, name: "*", namespace: flagger-system }
    - { kind: HelmRepository, name: "*", namespace: flagger-system }
    # ── new ──
    - { kind: HelmRelease, name: "*", namespace: otel-demo }
    - { kind: HelmRepository, name: "*", namespace: otel-demo }
    # ── end new ──
```

## 6. Deploy

```bash
git pull
git add apps/ infrastructure/dev-config/flux/notifications.yaml
git commit -m "OpenTelemetry demo"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get pods -n otel-demo -w
```

Expected: a few minutes until everything runs; Kafka is slowest.

## 7. Verify

### The shape

```bash
kubectl --context k3d-dev get deploy,sts,jobs,svc -n otel-demo
```

Expected: every workload and the Services between them, all ready.

sofka / k9s: `:pods otel-demo`, `ctrl-z` for stragglers, `d` on one. They
differ on the shape:

| sofka | k9s |
| --- | --- |
| `:workloads otel-demo` for every workload in one list; `:xray` from `:deploy otel-demo`; `X` on a `Pending` pod | `:xray deploy otel-demo` |

### The UIs

ExternalDNS names the route. Open `https://otel.kube.internal/` for the
shop, and `/jaeger/ui/`, `/grafana/`, `/loadgen/`, `/feature/` for the rest.

### Traces and flows

Nothing here changes Git:

| Try | Then look at |
| --- | --- |
| In Jaeger, pick service `frontend`, find a `checkout` trace | Every span, including the Kafka hop to `accounting` |
| Turn on `paymentFailure` in `/feature/` | Red spans in Jaeger, errors in Grafana. Turn it off again there. |

The same calls from the network's side, with Hubble's port-forward running
in another terminal:

```bash
cilium --context k3d-dev hubble port-forward     # terminal 1, leave running
hubble observe -n otel-demo -f                    # terminal 2
```

`paymentFailure` from the inside:

```bash
kubectl --context k3d-dev -n otel-demo logs deploy/payment -f
```

sofka / k9s: `l` on `payment`. sofka extra: in the logs view, `J` cycles the
JSON lines through raw, record and pretty, and `ctrl-z` leaves only the
errors.

## 8. Experiment

| Change | File | Result |
| --- | --- | --- |
| `LOCUST_USERS: "50"` under `components.load-generator.envOverrides` | `apps/dev/otel-demo/values.yaml` | More traffic everywhere. One commit, then remove it for the chart's 5. |

### 8.1 Jaeger on its own hostname

Kept from here on; exercise 4 builds on it.

**Problem:** Jaeger is only reachable under the shop's hostname.

**Change:** a second HTTPRoute in the same file, to Service `jaeger` on port
`16686`. It serves under `/jaeger/ui` because the chart sets that base path
for the proxy. It's pinned to the `http` listener on purpose: the wildcard
certificate covers one level, not `*.otel.kube.internal` ([refresher
4](04-cert-manager.md)), so on `https` Zen would reject it.

**Replace `apps/base/otel-demo/route.yaml`**

Before:
```yaml
# apps/base/otel-demo/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: otel
  namespace: otel-demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: https
  hostnames: ["otel.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: frontend-proxy
          port: 8080
```

After:
```yaml
# apps/base/otel-demo/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: otel
  namespace: otel-demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: https
  hostnames: ["otel.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: frontend-proxy
          port: 8080
# ── new ──
---
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: jaeger
  namespace: otel-demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: http
  hostnames: ["jaeger.otel.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: jaeger
          port: 16686
# ── end new ──
```

```bash
git pull
git add apps/base/otel-demo/route.yaml
git commit -m "otel-demo: Jaeger route"
git push
flux --context k3d-dev reconcile kustomization apps-base --with-source
curl -s -o /dev/null -w '%{http_code}\n' http://jaeger.otel.kube.internal/jaeger/ui/
```

Expected: `200` once ExternalDNS has the name. `/` on its own 404s: the base
path stays `/jaeger/ui` unless changed in values.

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| A route's backend isn't found | Some Service names depend on the release name | `kubectl --context k3d-dev get svc -n otel-demo` rather than guessing |
| Grafana or Jaeger break on their own hostname | They expect to be served under the proxy's paths | Root-URL settings in the values |
| Pods `Pending` | Memory: OpenSearch and Kafka are the heavy ones. `kubectl top nodes` is usage, but the scheduler places pods by requests | `kubectl --context k3d-dev get events -n otel-demo --field-selector reason=FailedScheduling`; sofka's `:nodes` has `%CPU/R` and `%MEM/R`, the share of each node already requested |
| Zen rejects `https://jaeger.otel.kube.internal` with `SSL_ERROR_BAD_CERT_DOMAIN` | `*.kube.internal` covers one label | Exercise 4 |
| Kafka consumers lag | The load generator is busy | Expected; [refresher 13](13-keda.md) scales on it |

## 10. Exercises

1. Take one page load and explain every service it touched, from the trace
   and from Hubble.
2. Turn on `kafkaQueueProblems` and find the lag in Grafana. Refresher 13
   builds on this.
3. Turn off the bundled Prometheus and Grafana in base values and point the
   collector at refresher 7's.
4. Serve Jaeger over HTTPS. The `https` listener's `*.kube.internal` already
   accepts the route, since Gateway API wildcards match any depth, but the
   certificate's `*` covers one label, so Zen rejects it with
   `SSL_ERROR_BAD_CERT_DOMAIN`. Add a second HTTPS listener for
   `*.otel.${CLUSTER_DOMAIN}` with its own Secret; cert-manager issues the
   certificate from the Gateway's annotation, as in refresher 4. The answer is
   below.
5. Harder: lock the namespace down with CiliumNetworkPolicies, one service at
   a time, using Hubble to see what each one needs. Allow the `ingress`
   entity into `frontend-proxy`. Finish with a default-deny that the shop
   still works behind. [Refresher 22](22-hubble.md) shows how to
   read the drops.

### Answer to exercise 4

**Change:** a listener `https-otel` for `*.otel.${CLUSTER_DOMAIN}`, with
Secret `otel-wildcard-tls`.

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
  annotations:
    cert-manager.io/cluster-issuer: ${CLUSTER_ISSUER}
spec:
  gatewayClassName: cilium
  listeners:
    - name: http
      protocol: HTTP
      port: 80
      allowedRoutes:
        namespaces:
          from: All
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
  annotations:
    cert-manager.io/cluster-issuer: ${CLUSTER_ISSUER}
spec:
  gatewayClassName: cilium
  listeners:
    - name: http
      protocol: HTTP
      port: 80
      allowedRoutes:
        namespaces:
          from: All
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
    # ── new ──
    - name: https-otel
      protocol: HTTPS
      port: 443
      hostname: "*.otel.${CLUSTER_DOMAIN}"
      allowedRoutes:
        namespaces:
          from: All
      tls:
        mode: Terminate
        certificateRefs:
          - name: otel-wildcard-tls
    # ── end new ──
```

**Change:** the Jaeger route moves from `http` to `https-otel`. Plain HTTP
for `jaeger.otel` then gets the redirect: Gateway API wildcards match any
depth, so the redirect's `*.${CLUSTER_DOMAIN}` covers it.

**Replace `apps/base/otel-demo/route.yaml`**

Before:
```yaml
# apps/base/otel-demo/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: otel
  namespace: otel-demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: https
  hostnames: ["otel.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: frontend-proxy
          port: 8080
---
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: jaeger
  namespace: otel-demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: http
  hostnames: ["jaeger.otel.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: jaeger
          port: 16686
```

After:
```yaml
# apps/base/otel-demo/route.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: otel
  namespace: otel-demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
      sectionName: https
  hostnames: ["otel.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: frontend-proxy
          port: 8080
---
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: jaeger
  namespace: otel-demo
spec:
  parentRefs:
    - name: web
      namespace: gateway
      # ── new ──
      sectionName: https-otel
      # ── end new ──
  hostnames: ["jaeger.otel.${CLUSTER_DOMAIN}"]
  rules:
    - backendRefs:
        - name: jaeger
          port: 16686
```

```bash
git pull
git add infrastructure/base/gateway/gateway.yaml apps/base/otel-demo/route.yaml
git commit -m "Gateway: HTTPS listener for *.otel"
git push
flux --context k3d-dev reconcile kustomization infra-base --with-source
kubectl --context k3d-dev get certificates -n gateway -w
echo | openssl s_client -connect jaeger.otel.kube.internal:443 \
  -servername jaeger.otel.kube.internal 2>/dev/null | openssl x509 -noout -ext subjectAltName
curl -s -o /dev/null -w '%{http_code}\n' https://jaeger.otel.kube.internal/jaeger/ui/
curl -s -o /dev/null -w '%{http_code}\n' http://jaeger.otel.kube.internal/jaeger/ui/
```

Expected: two Certificates, `wildcard-tls` and `otel-wildcard-tls`, then
`200` over HTTPS and `301` over HTTP. Both listeners share port 443, and
Envoy picks the certificate from the SNI, the most specific hostname
winning. Then open <https://jaeger.otel.kube.internal/jaeger/ui/> in Zen.

## 11. Summary

- One HelmRelease runs about 20 services, Kafka, feature flags and a full
  telemetry stack.
- `frontend-proxy` serves the shop and every UI under `otel.kube.internal`.
- Traces in Jaeger and flows in Hubble show the same calls from the
  application and the network side.
- [Refresher 12](12-istio-ambient.md) plans Istio ambient beside Cilium;
  [refresher 13](13-keda.md) scales the shop's Kafka consumer.

**Further reading**

- [OpenTelemetry Demo architecture](https://opentelemetry.io/docs/demo/architecture/)
- [OpenTelemetry Demo on Kubernetes](https://opentelemetry.io/docs/demo/kubernetes-deployment/)
- [OpenTelemetry Demo feature flags](https://opentelemetry.io/docs/demo/feature-flags/)
