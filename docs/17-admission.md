# 17. Admission: mutating webhooks and policies

Run everything from the repo root; every path is relative to it:

```bash
cd ~/repos/personal/kube_local
```

## What we're building

Every new pod in the shop gets a seccomp profile it didn't ask for, from a
`MutatingAdmissionPolicy` in Git. cert-manager's webhook survives losing a
pod or a node, and Prometheus alerts when any webhook stops answering.

**Every write passes through admission before it's stored, and a webhook that's down can stop writes.**

**Why:** admission is where clusters inject defaults, sidecars and AWS
credentials (IRSA is a mutating webhook). It's also where one missing pod
blocks every Certificate, Chaos Mesh Schedule or Flux layer that its webhook
covers. On EKS you meet both on day one.

![A write through admission: kubectl or a controller, then mutating admission (built-in plugins, MutatingAdmissionPolicy, webhooks), schema validation, validating admission (PodSecurity, ValidatingAdmissionPolicy, webhooks), then stored in etcd](images/17-admission.svg)

## 1. Concepts

### The chain

The API server runs every create, update and delete through these steps, in
order. Reads skip them.

| Step | Does | Can |
| --- | --- | --- |
| Authentication, authorisation | Who is asking, and may they | Reject |
| Mutating admission | Changes the object: defaults, injected fields, labels | Change, or reject |
| Schema validation | Is the changed object valid for its kind | Reject |
| Validating admission | Checks the final object | Accept or reject, never change |
| etcd | Stores it; only now do controllers see it | |

Mutating comes first so validation checks what will actually be stored: a
policy that requires a seccomp profile accepts a pod a mutation gave one to.

### Who takes part

Three kinds of thing run in each admission step:

| Kind | Runs | Configured by |
| --- | --- | --- |
| Built-in plugins | Inside the API server, compiled in | k3s's `--enable-admission-plugins`; on EKS, AWS chooses |
| `MutatingAdmissionPolicy`, `ValidatingAdmissionPolicy` | Inside the API server: CEL expressions, no pod | A policy, and a `...PolicyBinding` that says where it applies |
| `MutatingWebhookConfiguration`, `ValidatingWebhookConfiguration` | In a pod: the API server sends an HTTPS request and waits | One per chart, usually; each lists one or more webhooks |

The built-in plugins already mutate: `ServiceAccount` mounts the token,
`LimitRanger` fills in requests from a `LimitRange`, `DefaultStorageClass`
sets a PVC's class. The API server's own metrics list them:

```bash
curl -s --data-urlencode 'query=count by (type, name) (apiserver_admission_controller_admission_duration_seconds_count{job="apiserver"})' \
  https://prometheus.kube.internal/api/v1/query | jq -r '.data.result[].metric | "\(.type)  \(.name)"' | sort
```

Expected: about 30 plugins. `MutatingAdmissionPolicy` and
`MutatingAdmissionWebhook` are among the `admit` ones, `PodSecurity`,
`ValidatingAdmissionPolicy` and `ValidatingAdmissionWebhook` among the
`validate` ones. The two `...Webhook` plugins are what call every webhook
configuration.

### A webhook's fields

Each entry under a configuration's `webhooks:` has these:

| Field | Says |
| --- | --- |
| `rules` | Which groups, kinds and operations it's sent |
| `namespaceSelector`, `objectSelector` | Which namespaces and objects, by label |
| `matchConditions` | CEL that must be true too, checked in the API server before any call |
| `clientConfig.service`, `clientConfig.caBundle` | Where to send the request, and the CA the webhook's serving certificate must chain to |
| `failurePolicy` | `Fail`: no answer means reject. `Ignore`: no answer means let it through unchecked |
| `timeoutSeconds` | How long the API server waits: 1 to 30 |
| `sideEffects` | `None`: safe to call on `--dry-run=server`. `Some` or `Unknown`: dry runs it covers are rejected |
| `reinvocationPolicy` | Mutating only. `IfNeeded` runs it again if a later webhook changed the object |

`failurePolicy` decides what an outage costs:

![What happens to a request: failurePolicy Fail with the webhook up is admitted; Fail with it down is rejected; Ignore with it down goes through unchecked; a broken MutatingAdmissionPolicy with Fail is rejected, with Ignore unchecked](images/17-failure-policy.svg)

### Who keeps `caBundle` current

The API server only trusts a webhook whose certificate chains to its
`caBundle`. cert-manager's cainjector fills it in on any configuration
annotated `cert-manager.io/inject-ca-from-secret`, and rewrites it when the
CA rotates. cert-manager's own webhook uses it on itself, and many charts
borrow it.

### A policy or a webhook

| | `MutatingAdmissionPolicy` | Mutating webhook |
| --- | --- | --- |
| Runs | In the API server | In a pod you run, over HTTPS |
| Can be down | No: there's no pod | Yes, and `failurePolicy` decides the cost |
| Can do | Patch the object from itself, its namespace and its parameters | Anything code can: look things up, call out |
| Network, TLS, `caBundle` | None | All of them, and on EKS a path from the control plane |
| Written in | CEL, in a YAML file | Whatever the webhook's author used |

Reach for a policy first. A webhook earns its pod when the decision needs
something the object doesn't carry: a registry's signatures, an IAM role, a
sidecar's version.

## 2. On EKS

- **The network path.** The EKS control plane calls webhooks from ENIs in
  your VPC. With the VPC CNI, pods have VPC addresses, and the cluster
  security group must reach the webhook's port on the nodes. A webhook on a
  port your node group's rules don't open answers
  `context deadline exceeded`.
- **Overlay CNIs.** With Cilium or Calico in overlay mode, the control plane
  can't reach pod addresses at all. Webhooks then run with
  `hostNetwork: true` on a port the kubelet doesn't use: cert-manager's
  chart documents exactly this with `webhook.hostNetwork` and
  `webhook.securePort`.
- **IRSA is a mutating webhook.** The EKS Pod Identity Webhook, run by AWS,
  adds `AWS_ROLE_ARN`, `AWS_WEB_IDENTITY_TOKEN_FILE` and a projected token
  to pods whose ServiceAccount has `eks.amazonaws.com/role-arn`. Refresher 19
  (planned) builds the same locally.
- **Opt-in by label is the norm.** The AWS Load Balancer Controller's pod
  webhook only covers namespaces labelled
  `elbv2.k8s.aws/pod-readiness-gate-inject: enabled`, the same pattern as
  this refresher's binding.
- **`MutatingAdmissionPolicy`** works on any EKS version that serves it at
  `admissionregistration.k8s.io/v1`. Check with the first command in
  [Prerequisites](#3-prerequisites).

## 3. Prerequisites

![Prerequisites: Kubernetes 1.36 serving MutatingAdmissionPolicy (k3s); cert-manager, whose webhook this refresher hardens (refresher 4); Prometheus scraping the API server (refresher 7); the OpenTelemetry Demo, whose namespace opts in (refresher 11); KEDA and Chaos Mesh, whose webhooks are in the inventory (refreshers 13, 16); kubectl, helm, flux, git, curl, jq, sofka or k9s](images/17-prerequisites.svg)

From [refresher 4](04-cert-manager.md), [refresher 7](07-monitoring.md),
[refresher 11](11-otel-demo.md), [refresher 13](13-keda.md) and
[refresher 16](16-chaos.md); tools from [refresher 0](00-tools.md). Check them:

```bash
kubectl --context k3d-dev api-resources --api-group=admissionregistration.k8s.io
kubectl --context k3d-dev get deploy -n cert-manager cert-manager-webhook
kubectl --context k3d-dev get pods -n otel-demo
```

Expected: the six admission kinds, all at `v1`; the webhook `1/1`; every
shop pod Running.

**Example only: expected output, the first command**
```text
NAME                                SHORTNAMES   APIVERSION                        NAMESPACED   KIND
mutatingadmissionpolicies                        admissionregistration.k8s.io/v1   false        MutatingAdmissionPolicy
mutatingadmissionpolicybindings                  admissionregistration.k8s.io/v1   false        MutatingAdmissionPolicyBinding
mutatingwebhookconfigurations                    admissionregistration.k8s.io/v1   false        MutatingWebhookConfiguration
validatingadmissionpolicies                      admissionregistration.k8s.io/v1   false        ValidatingAdmissionPolicy
validatingadmissionpolicybindings                admissionregistration.k8s.io/v1   false        ValidatingAdmissionPolicyBinding
validatingwebhookconfigurations                  admissionregistration.k8s.io/v1   false        ValidatingWebhookConfiguration
```

## 4. By hand, for comparison

> [!NOTE]
> Read this, don't run it. Below, Flux applies all of it from Git.

By hand, it's a policy file, a label, and a Helm upgrade:

**Example only: don't run it**
```bash
kubectl --context k3d-dev apply -f seccomp.yaml
kubectl --context k3d-dev label namespace otel-demo kube.internal/seccomp-default=enabled
helm --kube-context k3d-dev upgrade cert-manager oci://quay.io/jetstack/charts/cert-manager \
  --version v1.21.2 -n cert-manager --reuse-values \
  --set webhook.replicaCount=2 --set webhook.podDisruptionBudget.enabled=true
```

None of it shows in Git. After a rebuild, pods come up without the profile
and nobody knows why; helm-controller would also undo the upgrade at its
next reconcile.

## 5. Configure

| Kind | Name | File | Change |
| --- | --- | --- | --- |
| MutatingAdmissionPolicy, MutatingAdmissionPolicyBinding | `seccomp-runtime-default` | `infrastructure/base/admission/seccomp.yaml` | New |
| Namespace | `otel-demo` | `apps/base/otel-demo/namespace.yaml` | Gains the opt-in label |
| ConfigMap | `cert-manager/cert-manager-values-base` | `infrastructure/base/cert-manager/values.yaml` | Two webhook replicas, a PodDisruptionBudget, spread over nodes |
| PrometheusRule | `monitoring/admission` | `infrastructure/dev-config/admission/alerts.yaml` | New |

### 5.1 Look at what's already there

Nothing to change. Every chart that installed a webhook added a
configuration, and none of them asked:

```bash
kubectl --context k3d-dev get mutatingwebhookconfigurations,validatingwebhookconfigurations -o json \
  | jq -r '.items[] | [.kind, .metadata.name, (.webhooks | length), (.webhooks | map(.failurePolicy) | unique | join(",")), (.webhooks | map(.timeoutSeconds | tostring) | unique | join(","))] | @tsv' \
  | column -t
```

**Example only: expected output**
```text
MutatingWebhookConfiguration    cert-manager-webhook             1   Fail    30
MutatingWebhookConfiguration    chaos-mesh-mutation              19  Fail    5
MutatingWebhookConfiguration    kube-prometheus-stack-admission  1   Ignore  10
ValidatingWebhookConfiguration  cert-manager-webhook             1   Fail    30
ValidatingWebhookConfiguration  chaos-mesh-validation            19  Fail    5
ValidatingWebhookConfiguration  chaos-mesh-validation-auth       1   Fail    5
ValidatingWebhookConfiguration  keda-admission                   6   Ignore  10
ValidatingWebhookConfiguration  kube-prometheus-stack-admission  2   Ignore  10
```

The columns are the kind, the name, how many webhooks it holds, their
`failurePolicy` and their `timeoutSeconds`:

| Configuration | If its pod is gone |
| --- | --- |
| `cert-manager-webhook` | `Fail`: every Certificate, Issuer and CertificateRequest write is rejected. Unreachable rather than gone, each one waits 30 seconds first |
| `chaos-mesh-*` | `Fail`: no experiment or Schedule can be created or changed |
| `keda-admission` | `Ignore`: ScaledObjects go in unchecked |
| `kube-prometheus-stack-admission` | `Ignore`: PrometheusRules go in unchecked; a broken one only shows when Prometheus doesn't load it |

cert-manager's webhook is one pod, `Fail`, covering what every HTTPS route
depends on. 5.4 fixes that.

Its `caBundle` is cainjector's work:

```bash
kubectl --context k3d-dev get mutatingwebhookconfiguration cert-manager-webhook \
  -o jsonpath='{.metadata.annotations.cert-manager\.io/inject-ca-from-secret}{"\n"}'
[ "$(kubectl --context k3d-dev get mutatingwebhookconfiguration cert-manager-webhook -o jsonpath='{.webhooks[0].clientConfig.caBundle}')" \
  = "$(kubectl --context k3d-dev -n cert-manager get secret cert-manager-webhook-ca -o jsonpath='{.data.ca\.crt}')" ] \
  && echo same || echo different
```

**Example only: expected output**
```text
cert-manager/cert-manager-webhook-ca
same
```

sofka / k9s: `:mutatingwebhookconfigurations`, `:validatingwebhookconfigurations`,
`y` on one for its YAML.

### 5.2 A default seccomp profile

**Problem:** no pod in the shop sets a seccomp profile, so every container
runs `Unconfined`: any syscall the kernel offers. Pod Security's `restricted`
level, which refresher 18 (planned) enforces, requires one.

**Change:** a `MutatingAdmissionPolicy` that sets the pod's
`securityContext.seccompProfile.type: RuntimeDefault` when the pod has none,
and a binding that applies it only in namespaces labelled
`kube.internal/seccomp-default: enabled`. Both are built-in kinds, so they
go in `infra-base` with no CRD to wait for.

```bash
mkdir -p infrastructure/base/admission
```

**Write `infrastructure/base/admission/seccomp.yaml`**
```yaml
# infrastructure/base/admission/seccomp.yaml
apiVersion: admissionregistration.k8s.io/v1
kind: MutatingAdmissionPolicy
metadata:
  name: seccomp-runtime-default
spec:
  matchConstraints:
    resourceRules:
      - apiGroups: [""]
        apiVersions: ["v1"]
        operations: ["CREATE"]
        resources: ["pods"]
  matchConditions:
    - name: no-pod-seccomp-profile
      expression: >-
        !has(object.spec.securityContext) ||
        !has(object.spec.securityContext.seccompProfile)
  failurePolicy: Fail
  reinvocationPolicy: Never
  mutations:
    - patchType: ApplyConfiguration
      applyConfiguration:
        expression: >-
          Object{
            spec: Object.spec{
              securityContext: Object.spec.securityContext{
                seccompProfile: Object.spec.securityContext.seccompProfile{
                  type: "RuntimeDefault"
                }
              }
            }
          }
---
apiVersion: admissionregistration.k8s.io/v1
kind: MutatingAdmissionPolicyBinding
metadata:
  name: seccomp-runtime-default
spec:
  policyName: seccomp-runtime-default
  matchResources:
    namespaceSelector:
      matchLabels:
        kube.internal/seccomp-default: enabled
```

| Field | Why |
| --- | --- |
| Policy `spec.matchConstraints` | Pods, on `CREATE` only: a running pod's securityContext can't change anyway |
| Policy `spec.matchConditions` | Leaves a pod that chose its own profile alone, `Unconfined` included |
| Policy `spec.failurePolicy: Fail` | A broken expression rejects pods rather than letting them in without the profile; [Experiment](#8-experiment) tries both |
| Policy `mutations[].patchType: ApplyConfiguration` | A server-side-apply-style patch: it merges into what's there instead of replacing `securityContext` |
| Binding `spec.matchResources.namespaceSelector` | Opt-in by namespace label, so nothing else changes until a namespace asks |

It mutates pods, not Deployments. helm-controller's Deployments in Git and in
the cluster stay identical, so nothing drifts; only the pods carry the
profile.

### 5.3 Opt the shop in

**Change:** the label on namespace `otel-demo`.

**Replace `apps/base/otel-demo/namespace.yaml`**

Before:
```yaml
# apps/base/otel-demo/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: otel-demo
```

After:
```yaml
# apps/base/otel-demo/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: otel-demo
  # ── new ──
  labels:
    kube.internal/seccomp-default: enabled
  # ── end new ──
```

### 5.4 cert-manager's webhook, highly available

**Problem:** one webhook pod with `failurePolicy: Fail`. Drain its node, or
lose it, and every Certificate write is rejected until it's back. Flux's
Kustomization `infra-dev-config` fails with it, because kustomize-controller
dry-runs every object before applying any.

**Change:** two replicas on different nodes, and a PodDisruptionBudget so a
drain never takes both. All three are chart values, at v1.21.2.

**Replace `infrastructure/base/cert-manager/values.yaml`**

Before:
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

After:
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
    # ── new ──
    webhook:
      replicaCount: 2
      podDisruptionBudget:
        enabled: true
        minAvailable: 1
      topologySpreadConstraints:
        - maxSkew: 1
          topologyKey: kubernetes.io/hostname
          whenUnsatisfiable: ScheduleAnyway
          labelSelector:
            matchLabels:
              app.kubernetes.io/instance: cert-manager
              app.kubernetes.io/component: webhook
    # ── end new ──
```

| Value | Why |
| --- | --- |
| `webhook.replicaCount: 2` | The chart's own advice for production; one pod can go and requests still get an answer |
| `webhook.podDisruptionBudget.minAvailable: 1` | A drain evicts one webhook pod at a time and waits for it to come back elsewhere |
| `webhook.topologySpreadConstraints` | Prefers different nodes, so losing a node doesn't take both. `ScheduleAnyway`, not `DoNotSchedule`: two pods on one node beat one pod |

The controller and cainjector stay at one replica: they reconcile in the
background, and a minute without them delays a renewal, nothing more.

### 5.5 Alerts for admission

**Problem:** a webhook that's down shows up as someone else's failure: a
Kustomization not Ready, a Certificate that never appears, a ScaledObject
that went in unchecked. The API server counts every case.

**Change:** a PrometheusRule with four alerts on the API server's admission
metrics. PrometheusRule is a CRD from `prometheus-operator-crds`, so it goes
in `infra-dev-config` ([refresher 4](04-cert-manager.md) step 5.3).

```bash
mkdir -p infrastructure/dev-config/admission
```

**Write `infrastructure/dev-config/admission/alerts.yaml`**
```yaml
# infrastructure/dev-config/admission/alerts.yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: admission
  namespace: monitoring
  labels:
    release: kube-prometheus-stack   # Prometheus only loads rules with this label
spec:
  groups:
    - name: admission
      rules:
        - alert: AdmissionWebhookUnreachable
          expr: |
            sum by (name) (increase(apiserver_admission_webhook_rejection_count{job="apiserver", error_type="calling_webhook_error"}[5m])) > 0
          labels:
            severity: critical
          annotations:
            summary: "Webhook {{ $labels.name }} can't be reached, and requests it covers are rejected"
        - alert: AdmissionWebhookFailingOpen
          expr: |
            sum by (name) (increase(apiserver_admission_webhook_fail_open_count{job="apiserver"}[5m])) > 0
          labels:
            severity: warning
          annotations:
            summary: "Webhook {{ $labels.name }} can't be reached, and requests go through unchecked"
        - alert: AdmissionWebhookSlow
          expr: |
            histogram_quantile(0.99, sum by (name, type, le) (rate(apiserver_admission_webhook_admission_duration_seconds_bucket{job="apiserver"}[5m]))) > 1
          for: 10m
          labels:
            severity: warning
          annotations:
            summary: "Webhook {{ $labels.name }} takes over a second at p99"
        - alert: MutatingAdmissionPolicyErrors
          expr: |
            sum by (policy) (increase(apiserver_mutating_admission_policy_check_total{job="apiserver", error_type!="no_error"}[5m])) > 0
          labels:
            severity: warning
          annotations:
            summary: "MutatingAdmissionPolicy {{ $labels.policy }} is failing"
```

| Alert | Metric | Fires when |
| --- | --- | --- |
| `AdmissionWebhookUnreachable` | `apiserver_admission_webhook_rejection_count`, `error_type="calling_webhook_error"` | A `Fail` webhook didn't answer and the API server rejected the request (code `503`) |
| `AdmissionWebhookFailingOpen` | `apiserver_admission_webhook_fail_open_count` | An `Ignore` webhook didn't answer and the request went through unchecked |
| `AdmissionWebhookSlow` | `apiserver_admission_webhook_admission_duration_seconds` | One request in a hundred it covers waits over a second, for 10 minutes |
| `MutatingAdmissionPolicyErrors` | `apiserver_mutating_admission_policy_check_total` | A policy's expression failed, whatever its `failurePolicy` |

`{job="apiserver"}` matters: the kubelet's scrape carries the same series,
and counting both doubles every number.

## 6. Deploy

```bash
git pull
git add infrastructure/ apps/base/otel-demo/namespace.yaml
git commit -m "Admission: seccomp default, cert-manager webhook HA, alerts"
git push
flux --context k3d-dev reconcile kustomization flux-system --with-source
kubectl --context k3d-dev -n otel-demo rollout restart deployment,statefulset,daemonset
```

| Command | Does |
| --- | --- |
| `flux reconcile kustomization flux-system --with-source` | Fetches now; `infra-base` applies the policy and the new values, `apps-base` the label, `infra-dev-config` the rule |
| `kubectl rollout restart` | Recreates every shop pod. Admission only sees writes: pods that already exist keep the spec they were admitted with |

The shop's HelmRelease has no drift detection, so helm-controller leaves the
restart annotation alone.

## 7. Verify

### The policy

```bash
kubectl --context k3d-dev get mutatingadmissionpolicies,mutatingadmissionpolicybindings
```

**Example only: expected output**
```text
NAME                                                                           MUTATIONS   PARAMKIND   AGE
mutatingadmissionpolicy.admissionregistration.k8s.io/seccomp-runtime-default   1           <unset>     3s

NAME                                                                                  POLICYNAME                PARAMREF   AGE
mutatingadmissionpolicybinding.admissionregistration.k8s.io/seccomp-runtime-default   seccomp-runtime-default   <unset>    3s
```

### What it does to a new pod

`--dry-run=server` runs the whole admission chain and stores nothing, so it
shows exactly what a pod would become. Three pods: in the shop, in an
unlabelled namespace, and one that brings its own profile:

```bash
kubectl --context k3d-dev -n otel-demo run seccomp-check --image=registry.k8s.io/pause:3.10 \
  --dry-run=server -o jsonpath='{.spec.securityContext}{"\n"}'
kubectl --context k3d-dev -n default run seccomp-check --image=registry.k8s.io/pause:3.10 \
  --dry-run=server -o jsonpath='{.spec.securityContext}{"\n"}'
kubectl --context k3d-dev -n otel-demo run seccomp-check --image=registry.k8s.io/pause:3.10 \
  --overrides='{"spec":{"securityContext":{"seccompProfile":{"type":"Unconfined"}}}}' \
  --dry-run=server -o jsonpath='{.spec.securityContext}{"\n"}'
```

**Example only: expected output**
```text
{"seccompProfile":{"type":"RuntimeDefault"}}
{}
{"seccompProfile":{"type":"Unconfined"}}
```

### The shop's pods

```bash
kubectl --context k3d-dev -n otel-demo get pods \
  -o custom-columns='NAME:.metadata.name,SECCOMP:.spec.securityContext.seccompProfile.type'
kubectl --context k3d-dev -n otel-demo get deploy cart -o json \
  | jq '.spec.template.spec.securityContext.seccompProfile'
```

Expected: `RuntimeDefault` on every pod, and `null` for the Deployment's
template. The pods carry the profile; what helm-controller manages doesn't.

### cert-manager's webhook

```bash
kubectl --context k3d-dev -n cert-manager get deploy cert-manager-webhook
kubectl --context k3d-dev -n cert-manager get pdb
kubectl --context k3d-dev -n cert-manager get pods -l app.kubernetes.io/component=webhook -o wide
```

**Example only: expected output, the first two commands**
```text
NAME                   READY   UP-TO-DATE   AVAILABLE   AGE
cert-manager-webhook   2/2     2            2           15d
NAME                   MIN AVAILABLE   MAX UNAVAILABLE   ALLOWED DISRUPTIONS   AGE
cert-manager-webhook   1               N/A               1                     9s
```

Expected from the third: the two pods on different nodes.

### What admission costs

The 99th-percentile time each webhook adds to a request, over the last hour:

```bash
curl -s --data-urlencode 'query=histogram_quantile(0.99, sum by (name, type, le) (rate(apiserver_admission_webhook_admission_duration_seconds_bucket{job="apiserver"}[1h])))' \
  https://prometheus.kube.internal/api/v1/query \
  | jq -r '.data.result[] | "\(.metric.type)  \(.metric.name)  \(.value[1])s"'
```

**Example only: expected output, trimmed; numbers vary**
```text
validating  webhook.cert-manager.io  0.02476s
```

Only webhooks that received requests in that hour appear. The four alerts
are loaded, and quiet:

```bash
curl -s https://prometheus.kube.internal/api/v1/rules \
  | jq -r '.data.groups[] | select(.name == "admission") | .rules[] | "\(.name)  \(.state)"'
```

Expected: the four alerts from 5.5, each `inactive`.

sofka / k9s: `:mutatingadmissionpolicies`, then `:pdb cert-manager`.

## 8. Experiment

### 8.1 Take cert-manager's webhook away

The surprise: one webhook down stops a whole Flux layer, objects it has
nothing to do with included.

**Change:** no webhook pods at all. Two replicas and a PDB protect against a
drain, not against this.

**Replace `infrastructure/base/cert-manager/values.yaml`**

Before:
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
    webhook:
      replicaCount: 2
      podDisruptionBudget:
        enabled: true
        minAvailable: 1
      topologySpreadConstraints:
        - maxSkew: 1
          topologyKey: kubernetes.io/hostname
          whenUnsatisfiable: ScheduleAnyway
          labelSelector:
            matchLabels:
              app.kubernetes.io/instance: cert-manager
              app.kubernetes.io/component: webhook
```

After:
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
    webhook:
      # ── new ──
      replicaCount: 0
      # ── end new ──
      podDisruptionBudget:
        enabled: true
        minAvailable: 1
      topologySpreadConstraints:
        - maxSkew: 1
          topologyKey: kubernetes.io/hostname
          whenUnsatisfiable: ScheduleAnyway
          labelSelector:
            matchLabels:
              app.kubernetes.io/instance: cert-manager
              app.kubernetes.io/component: webhook
```

```bash
git pull
git add infrastructure/base/cert-manager/values.yaml
git commit -m "cert-manager: no webhook pods (experiment)"
git push
flux --context k3d-dev reconcile kustomization infra-base --with-source
kubectl --context k3d-dev -n cert-manager get deploy cert-manager-webhook -w
```

Expected: `0/0`.

**Change:** [refresher 4](04-cert-manager.md)'s throwaway Certificate, in
`infra-dev-config`.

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

First, what the API server says, without Flux in the way:

```bash
kubectl --context k3d-dev apply --dry-run=server -f infrastructure/dev-config/cert-manager/test-certificate.yaml
```

**Example only: expected output**
```text
Error from server (InternalError): error when creating "infrastructure/dev-config/cert-manager/test-certificate.yaml": Internal error occurred: failed calling webhook "webhook.cert-manager.io": failed to call webhook: Post "https://cert-manager-webhook.cert-manager.svc:443/validate?timeout=30s": no endpoints available for service "cert-manager-webhook"
```

A ConfigMap goes through at the same moment: the webhook's `rules` only
cover `cert-manager.io` and `acme.cert-manager.io`.

Then through Flux:

```bash
git add infrastructure/dev-config/cert-manager/test-certificate.yaml
git commit -m "cert-manager: test certificate (experiment)"
git push
flux --context k3d-dev reconcile kustomization infra-dev-config --with-source
kubectl --context k3d-dev -n flux-system get kustomization infra-dev-config \
  -o jsonpath='{.status.conditions[?(@.type=="Ready")].message}{"\n"}'
curl -s https://prometheus.kube.internal/api/v1/alerts \
  | jq -r '.data.alerts[] | select(.labels.alertname | startswith("Admission")) | "\(.labels.alertname)  \(.labels.name)  \(.state)"'
```

Expected:

- The reconcile fails. Ready's message carries the same
  `failed calling webhook "webhook.cert-manager.io"` and
  `no endpoints available for service "cert-manager-webhook"`.
- Nothing else in `infra-dev-config` can change while it fails: not the
  ClusterIssuer, not the PrometheusRule, not the Discord Alert, not the
  FluxInstance that upgrades Flux itself.
  kustomize-controller dry-runs the objects before applying them, and one
  failure stops the apply.
- `AdmissionWebhookUnreachable` for `webhook.cert-manager.io`, `firing`:
  kustomize-controller retries every minute (`retryInterval`), and each try
  is another rejection.

sofka / k9s: `:kustomizations flux-system`; sofka `X` on `infra-dev-config`
for the message.

Put the webhook back and drop the Certificate:

**Replace `infrastructure/base/cert-manager/values.yaml`**

Before:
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
    webhook:
      replicaCount: 0
      podDisruptionBudget:
        enabled: true
        minAvailable: 1
      topologySpreadConstraints:
        - maxSkew: 1
          topologyKey: kubernetes.io/hostname
          whenUnsatisfiable: ScheduleAnyway
          labelSelector:
            matchLabels:
              app.kubernetes.io/instance: cert-manager
              app.kubernetes.io/component: webhook
```

After:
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
    webhook:
      # ── new ──
      replicaCount: 2
      # ── end new ──
      podDisruptionBudget:
        enabled: true
        minAvailable: 1
      topologySpreadConstraints:
        - maxSkew: 1
          topologyKey: kubernetes.io/hostname
          whenUnsatisfiable: ScheduleAnyway
          labelSelector:
            matchLabels:
              app.kubernetes.io/instance: cert-manager
              app.kubernetes.io/component: webhook
```

```bash
git rm infrastructure/dev-config/cert-manager/test-certificate.yaml
git add infrastructure/base/cert-manager/values.yaml
git commit -m "cert-manager: webhook back, test certificate gone"
git push
flux --context k3d-dev reconcile kustomization infra-base --with-source
flux --context k3d-dev reconcile kustomization infra-dev-config
```

Expected: the webhook `2/2`, `infra-dev-config` Ready, and the alert
resolved within five minutes. The Certificate was never admitted, so there's
no Secret to clean up.

### 8.2 Changes worth knowing

Each row is one commit, then its revert. Try any you like. Rows on the
policy need a restart afterwards, as in [Deploy](#6-deploy), to show on
pods; the dry-run from [Verify](#what-it-does-to-a-new-pod) shows them at
once.

| Change | File | Result |
| --- | --- | --- |
| The label removed | `apps/base/otel-demo/namespace.yaml` | New pods come up with no profile. Running pods keep theirs until recreated. |
| `type: "RuntimeDefault"` misspelt `typ: "RuntimeDefault"` | `infrastructure/base/admission/seccomp.yaml` | The API server accepts the policy. Every new pod in the shop is then rejected: `policy 'seccomp-runtime-default' with binding 'seccomp-runtime-default' denied request: error applying patch: failed to convert patch object to typed object: .spec.securityContext.seccompProfile.typ: field not declared in schema`. ReplicaSets show `FailedCreate`; `MutatingAdmissionPolicyErrors` fires. |
| The same misspelling, and `failurePolicy: Ignore` | `infrastructure/base/admission/seccomp.yaml` | Pods start, without the profile. Only `MutatingAdmissionPolicyErrors` says anything. |
| `operations: ["CREATE", "UPDATE"]` | `infrastructure/base/admission/seccomp.yaml` | No visible change: a pod's securityContext can't change after creation, so updates have nothing to patch. Every pod update now runs the policy, for nothing. |

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Every Certificate write fails: `no endpoints available for service "cert-manager-webhook"` | No webhook pod is Ready, and the webhook is `Fail` | Bring a pod back; 5.4 keeps two |
| A Kustomization stuck on one object's webhook, its other objects not applied either | kustomize-controller dry-runs every object before applying any | Fix the webhook, then `flux --context k3d-dev reconcile kustomization` it |
| `context deadline exceeded` calling a webhook | The API server can't reach the pod: a NetworkPolicy, an EKS security group, or an overlay CNI | Open the path. On EKS with an overlay, `hostNetwork: true` and a free port (exercise 3) |
| `x509: certificate signed by unknown authority` calling a webhook | `caBundle` doesn't match the serving certificate: cainjector down, or the annotation missing | Check `cert-manager-cainjector`, and 5.1's `same` check |
| Shop pods have no seccomp profile | Created before the policy, or the namespace label is missing | Restart them ([Deploy](#6-deploy)); check the label |
| A shop pod crashes once it has `RuntimeDefault` | It makes a syscall the runtime's default profile blocks | Give it its own `seccompProfile` in its chart values: the policy leaves pods that set one. Or remove the namespace label |
| The policy was accepted, then pods are rejected with `field not declared in schema` | The API server doesn't type-check an `ApplyConfiguration` against the schema until it runs | Fix the expression; dry-run a pod before committing ([Verify](#what-it-does-to-a-new-pod)) |
| A drain waits on `cert-manager-webhook` | The PDB keeps one pod; the other isn't Ready yet | Wait for it, or find out why it isn't Ready |
| Every series in the admission alerts counts double | The kubelet's scrape carries the API server's metrics too | Keep `{job="apiserver"}` in every expression |

> [!WARNING]
> A webhook with `failurePolicy: Fail` that matches pods in its own
> namespace can't come back: its new pod needs the webhook that isn't
> running. Exclude its namespace and `kube-system` with a
> `namespaceSelector`. A `MutatingAdmissionPolicy` has no pod, so it can't
> lock itself out.

> [!NOTE]
> A `MutatingAdmissionPolicy` sees the object, its namespace and its
> parameters, nothing else. It can't call out, so it can't check a
> signature or look up an IAM role: that's what webhooks are for.

## 10. Exercises

1. Find the slowest webhook over the last day in Prometheus, and say what
   it covers and what its `failurePolicy` costs when it's down.
2. A second policy and binding, beside 5.2's: `allowPrivilegeEscalation:
   false` on every container that doesn't set it. In the expression,
   `object.spec.containers.filter(...)` picks those containers and `.map(c,
   Object.spec.containers{name: c.name, securityContext: ...})` patches each
   by name. A separate policy, because 5.2's `matchConditions` skip pods that
   set their own profile. Check with the dry-run before committing.
3. EKS with an overlay CNI: run cert-manager's webhook with
   `webhook.hostNetwork: true` and `webhook.securePort: 10260` (10250 is
   the kubelet's). The pods take node addresses, and a
   `kubectl --context k3d-dev apply --dry-run=server` of the test
   Certificate still answers `created (server dry run)`. Then revert.
4. Harder: prove mutation runs before validation. A `ValidatingAdmissionPolicy`
   requiring `object.spec.securityContext.seccompProfile` on every pod, with
   a binding whose `validationActions: [Warn]` warns instead of rejecting.
   The shop's dry-run pod passes quietly, because 5.2 gave it the profile
   first; one in `default` prints `Warning: Validation failed for
   ValidatingAdmissionPolicy`. Refresher 18 (planned) turns this into
   enforcement.

## 11. Coming from Argo CD

| | Argo CD | Flux |
| --- | --- | --- |
| A webhook changes a field Git also sets | The default diff shows OutOfSync; `ignoreDifferences`, or Server-Side Diff with `IncludeMutationWebhook=true` | kustomize-controller applies with server-side apply and finds drift with a server-side dry-run, which runs admission too, so both sides carry the mutation |
| A webhook mutates fields Git doesn't set | Not shown | Not shown |
| A webhook is down | The sync fails with the webhook's error | The Kustomization or HelmRelease fails; a Kustomization applies none of its objects ([8.1](#81-take-cert-managers-webhook-away)) |
| Policies and bindings | Ordinary resources in an Application | Ordinary files in a Kustomization's path |

## 12. Summary

- Every write goes through mutating admission, schema validation and
  validating admission before it's stored; mutation first, so validation
  checks the result.
- A `MutatingAdmissionPolicy` mutates inside the API server, with CEL and no
  pod; a binding with a `namespaceSelector` opts namespaces in.
- A webhook's `failurePolicy` decides an outage's cost: `Fail` rejects,
  `Ignore` lets it through unchecked. cert-manager's is `Fail`, so it runs
  two replicas with a PDB.
- The API server's admission metrics show unreachable, failing-open and slow
  webhooks, and failing policies.
- Refresher 18 ([planned](README.md#planned-refreshers)) enforces Pod Security
  `restricted`, which needs the profile set here.

**Further reading**

- [Kubernetes: admission control](https://kubernetes.io/docs/reference/access-authn-authz/admission-controllers/)
- [Kubernetes: mutating admission policy](https://kubernetes.io/docs/reference/access-authn-authz/mutating-admission-policy/)
- [Kubernetes: dynamic admission control, webhooks](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/)
- [Kubernetes: admission webhook good practices](https://kubernetes.io/docs/concepts/cluster-administration/admission-webhooks-good-practices/)
- [cert-manager: the webhook, and running it on EKS](https://cert-manager.io/docs/concepts/webhook/)
- [cert-manager CA injector](https://cert-manager.io/docs/concepts/ca-injector/)
- [Amazon EKS Pod Identity Webhook](https://github.com/aws/amazon-eks-pod-identity-webhook)
