# 11. OpenTelemetry Demo (microservices)

> You end up with: a 20-service shop at `otel.kube.internal`, every request
> traceable from the browser through gRPC calls and a Kafka hop, and the same
> calls visible in Hubble.

## What it is

The OpenTelemetry community's demo shop. It exists to show a realistic
microservices estate with telemetry everywhere, so it's ideal to deploy and
take apart. One Helm chart installs:

| Part | What |
| --- | --- |
| Services | About 20, in a dozen languages: frontend, cart, checkout, payment, shipping, currency, recommendation, ad, email, quote, accounting, fraud-detection... |
| Protocols | HTTP and gRPC between services; Kafka topic `orders` from checkout to `accounting` and `fraud-detection` |
| `frontend-proxy` | Envoy in front of everything on port 8080, serving the shop and every UI under one hostname |
| `load-generator` | Locust, simulating shoppers |
| `flagd` | Feature flags that inject faults on demand |
| Telemetry | An OpenTelemetry Collector receiving traces, metrics and logs, with bundled Jaeger, Prometheus, Grafana and OpenSearch |

```mermaid
flowchart LR
  you["Browser"] --> gw["Gateway web"] --> proxy["frontend-proxy :8080"]
  proxy --> fe["frontend"]
  proxy -->|"/jaeger/ui/ /grafana/<br/>/loadgen/ /feature/"| uis["UIs"]
  fe --> cart & checkout & rec["recommendation"] & ad
  checkout --> payment & shipping & currency & email
  checkout -->|"Kafka: orders"| kafka["kafka"]
  kafka --> accounting & fraud["fraud-detection"]
  fe & checkout & payment -.->|"OTLP"| col["otel-collector"]
  col -.-> jaeger & prom["prometheus"]
```

Every service sends **traces** to the collector over OTLP. A trace follows one
request across every service it touches; each hop is a span. That's what
makes this the right thing to learn microservices on: you can see them.

## On EKS

Any microservices estate, with the collector sending to AWS X-Ray, Amazon
Managed Prometheus or a vendor backend instead of the bundled Jaeger and
Prometheus.

## Requirements

**In the cluster**: Flux, the Gateway and ExternalDNS (lessons 2-3). About 6 GB
of free memory.

**On your machine**: `kubectl`, `helm`, `flux`, `hubble`, `curl`, and `sofka` or `k9s`
([lesson 0](00-tools.md)).

## By hand, for comparison

> [!NOTE]
> Read this, don't run it. Flux does the same from Git below.

By hand, the demo is one `helm` command with the chart's defaults, and a
route applied next to it:

**Example only: don't run it**
```sh
helm --kube-context k3d-dev upgrade --install otel-demo opentelemetry-demo \
  --repo https://open-telemetry.github.io/opentelemetry-helm-charts --version 0.42.4 \
  -n otel-demo --create-namespace
kubectl --context k3d-dev apply -f route.yaml
```

## Install with Flux

| Kind | Name | File |
| --- | --- | --- |
| Namespace | `otel-demo` | `~/repos/personal/kube_local/apps/base/otel-demo/namespace.yaml` |
| HelmRepository | `open-telemetry` | `~/repos/personal/kube_local/apps/base/otel-demo/source.yaml` |
| HelmRelease | `otel-demo` | `~/repos/personal/kube_local/apps/base/otel-demo/release.yaml` |
| ConfigMap | `otel-demo-values-base` | `~/repos/personal/kube_local/apps/base/otel-demo/values.yaml` |
| ConfigMap | `otel-demo-values-dev` | `~/repos/personal/kube_local/apps/dev/otel-demo/values.yaml` |
| HTTPRoute | `otel` | `~/repos/personal/kube_local/apps/base/otel-demo/route.yaml` |
| Alert, changed | `flux-system/discord` | `~/repos/personal/kube_local/infrastructure/dev-config/flux/notifications.yaml`: `otel-demo` |

### 1. The demo

Values you'd keep anywhere (components off, resources) go in base; hostnames,
root URLs and load in local. Both start empty: the chart's defaults.

```sh
mkdir -p ~/repos/personal/kube_local/apps/base/otel-demo ~/repos/personal/kube_local/apps/dev/otel-demo
```

**Write `~/repos/personal/kube_local/apps/base/otel-demo/namespace.yaml`**
```yaml
# ~/repos/personal/kube_local/apps/base/otel-demo/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: otel-demo
```

**Write `~/repos/personal/kube_local/apps/base/otel-demo/source.yaml`**
```yaml
# ~/repos/personal/kube_local/apps/base/otel-demo/source.yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: open-telemetry
  namespace: otel-demo
spec:
  interval: 1h
  url: https://open-telemetry.github.io/opentelemetry-helm-charts
```

**Write `~/repos/personal/kube_local/apps/base/otel-demo/release.yaml`**
```yaml
# ~/repos/personal/kube_local/apps/base/otel-demo/release.yaml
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

**Write `~/repos/personal/kube_local/apps/base/otel-demo/values.yaml`**
```yaml
# ~/repos/personal/kube_local/apps/base/otel-demo/values.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: otel-demo-values-base
  namespace: otel-demo
  labels:
    reconcile.fluxcd.io/watch: Enabled
data:
  values.yaml: "{}"
```

**Write `~/repos/personal/kube_local/apps/dev/otel-demo/values.yaml`**
```yaml
# ~/repos/personal/kube_local/apps/dev/otel-demo/values.yaml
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

**Write `~/repos/personal/kube_local/apps/base/otel-demo/route.yaml`**
```yaml
# ~/repos/personal/kube_local/apps/base/otel-demo/route.yaml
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

And its namespace in the Alert:

**Replace `~/repos/personal/kube_local/infrastructure/dev-config/flux/notifications.yaml`**

Before:
```yaml
# ~/repos/personal/kube_local/infrastructure/dev-config/flux/notifications.yaml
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
# ~/repos/personal/kube_local/infrastructure/dev-config/flux/notifications.yaml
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

### 2. Push and watch it come up

```sh
git -C ~/repos/personal/kube_local pull
git -C ~/repos/personal/kube_local add ~/repos/personal/kube_local/apps/ ~/repos/personal/kube_local/infrastructure/dev-config/flux/notifications.yaml
git -C ~/repos/personal/kube_local commit -m "OpenTelemetry demo"
git -C ~/repos/personal/kube_local push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev get pods -n otel-demo -w
```

A few minutes; Kafka is slowest.

```sh
kubectl --context k3d-dev get deploy,sts,jobs,svc -n otel-demo
```

The shape: every workload, and the Services between them. A `Pending` pod
says why in
`kubectl --context k3d-dev get events -n otel-demo --field-selector reason=FailedScheduling`.

sofka / k9s: `:pods otel-demo`, `ctrl-z` for stragglers, `d` on one. They
differ on the shape:

- sofka: `:workloads otel-demo` for every workload in one list; `:xray` from
  `:deploy otel-demo`. `X` on a `Pending` pod ([lesson 0](00-tools.md)).
- k9s: `:xray deploy otel-demo`.

ExternalDNS names the route. Open `https://otel.kube.internal/` for the shop,
and `/jaeger/ui/`, `/grafana/`, `/loadgen/`, `/feature/` for the rest.

## Iterate

First, look around; nothing here changes Git:

| Try | Then look at |
| --- | --- |
| In Jaeger, pick service `frontend`, find a `checkout` trace | Every span, including the Kafka hop to `accounting` |
| Turn on `paymentFailure` in `/feature/` | Red spans in Jaeger, errors in Grafana. Turn it off again there. |

The same calls from the network's side, with Hubble's port-forward running in
another terminal:

```sh
cilium --context k3d-dev hubble port-forward     # terminal 1, leave running
hubble observe -n otel-demo -f                    # terminal 2
```

`paymentFailure` from the inside:

```sh
kubectl --context k3d-dev -n otel-demo logs deploy/payment -f
```

sofka / k9s: `l` on `payment`. sofka extra: in the logs view, `J` cycles the
JSON lines through raw, record and pretty, and `ctrl-z` leaves only the errors.

Then change it through Git. New or changed lines sit between `# ── new ──` and
`# ── end new ──`.

### 1. Jaeger on its own hostname

Jaeger's Service is `jaeger`, port `16686`, and it serves under `/jaeger/ui`
because the chart sets that base path for the proxy. A second route in the
same file, kept from here on:

**Replace `~/repos/personal/kube_local/apps/base/otel-demo/route.yaml`**

Before:
```yaml
# ~/repos/personal/kube_local/apps/base/otel-demo/route.yaml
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
# ~/repos/personal/kube_local/apps/base/otel-demo/route.yaml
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

```sh
git -C ~/repos/personal/kube_local pull
git -C ~/repos/personal/kube_local add ~/repos/personal/kube_local/apps/base/otel-demo/route.yaml
git -C ~/repos/personal/kube_local commit -m "otel-demo: Jaeger route"
git -C ~/repos/personal/kube_local push
flux --context k3d-dev reconcile kustomization apps-base --with-source
curl -s -o /dev/null -w '%{http_code}\n' http://jaeger.otel.kube.internal/jaeger/ui/
```

`200` once ExternalDNS has the name. `/` on its own 404s: the base path stays
`/jaeger/ui` unless you change it in values. It's plain HTTP, pinned to the
`http` listener on purpose: the wildcard certificate covers one level, not
`*.otel.kube.internal` (lesson 4), so on `https` Zen would reject it. Exercise
4 fixes that.

### More load

`LOCUST_USERS: "50"` under `components.load-generator.envOverrides` in
`~/repos/personal/kube_local/apps/dev/otel-demo/values.yaml`: more traffic everywhere. One commit,
then remove it for the chart's 5.

## Exercises

1. Take one page load and explain every service it touched, from the trace
   and from Hubble.
2. Turn on `kafkaQueueProblems` and find the lag in Grafana. Lesson 13 builds
   on this.
3. Once lesson 7 is in: turn off the bundled Prometheus and Grafana in base
   values and point the collector at yours.
4. Serve Jaeger over HTTPS. The `https` listener's `*.kube.internal` already
   accepts the route, since Gateway API wildcards match any depth, but the
   certificate's `*` covers one label, so Zen rejects it with
   `SSL_ERROR_BAD_CERT_DOMAIN`. Add a second HTTPS listener for
   `*.otel.${CLUSTER_DOMAIN}` with its own Secret; cert-manager issues the
   certificate from the Gateway's annotation, as in lesson 4.

   **Answer**

   **Replace `~/repos/personal/kube_local/infrastructure/base/gateway/gateway.yaml`**

   Before:
   ```yaml
   # ~/repos/personal/kube_local/infrastructure/base/gateway/gateway.yaml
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
   # ~/repos/personal/kube_local/infrastructure/base/gateway/gateway.yaml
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

   Move the Jaeger route from `http` to the new listener. Plain HTTP for
   `jaeger.otel` then gets the redirect: Gateway API wildcards match any
   depth, so the redirect's `*.${CLUSTER_DOMAIN}` covers it.

   **Replace `~/repos/personal/kube_local/apps/base/otel-demo/route.yaml`**

   Before:
   ```yaml
   # ~/repos/personal/kube_local/apps/base/otel-demo/route.yaml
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
   # ~/repos/personal/kube_local/apps/base/otel-demo/route.yaml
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

   ```sh
   git -C ~/repos/personal/kube_local pull
   git -C ~/repos/personal/kube_local add ~/repos/personal/kube_local/infrastructure/base/gateway/gateway.yaml ~/repos/personal/kube_local/apps/base/otel-demo/route.yaml
   git -C ~/repos/personal/kube_local commit -m "Gateway: HTTPS listener for *.otel"
   git -C ~/repos/personal/kube_local push
   flux --context k3d-dev reconcile kustomization infra-base --with-source
   kubectl --context k3d-dev get certificates -n gateway -w
   echo | openssl s_client -connect jaeger.otel.kube.internal:443 \
     -servername jaeger.otel.kube.internal 2>/dev/null | openssl x509 -noout -ext subjectAltName
   curl -s -o /dev/null -w '%{http_code}\n' https://jaeger.otel.kube.internal/jaeger/ui/
   curl -s -o /dev/null -w '%{http_code}\n' http://jaeger.otel.kube.internal/jaeger/ui/
   ```

   Two Certificates, `wildcard-tls` and `otel-wildcard-tls`, then `200` over
   HTTPS and `301` over HTTP. Both listeners share port 443, and Envoy picks
   the certificate from the SNI, the most specific hostname winning. Then open
   <https://jaeger.otel.kube.internal/jaeger/ui/> in Zen.
5. Harder: lock the namespace down with CiliumNetworkPolicies, one service at a
   time, using Hubble to see what each one needs. Allow the `ingress` entity
   into `frontend-proxy`. Finish with a default-deny that the shop still works
   behind.

## Where it gets hard

- Check Service names with `get svc` rather than guessing; some depend on the
  release name.
- Grafana and Jaeger expect to be served under the proxy's paths. On their own
  hostname they may need root-URL settings in the values.
- Memory: OpenSearch and Kafka are the heavy ones. If pods are `Pending`, check
  `kubectl --context k3d-dev top nodes`. That's usage, but the scheduler places
  pods by requests: sofka's `:nodes` ([lesson 0](00-tools.md)) has `%CPU/R` and `%MEM/R`, the share of
  each node that pods have already asked for.
- The Kafka consumers lag when the load generator is busy. That's lesson 13.

## Links

- <https://opentelemetry.io/docs/demo/architecture/>
- <https://opentelemetry.io/docs/demo/kubernetes-deployment/>
- <https://opentelemetry.io/docs/demo/feature-flags/>
