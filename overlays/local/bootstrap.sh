#!/usr/bin/env bash
# Takes the CNI-less k3d cluster to ready: Cilium, LB pool, and BIND for kube.internal.
set -euo pipefail

CLUSTER="${1:-dev}"
CONTEXT="k3d-${CLUSTER}"
GATEWAY_API_VERSION="v1.6.3"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${HERE}/../.."

# Flux owns the release; install the version it would.
CILIUM_VERSION="$(yq '.spec.chart.spec.version' "${ROOT}/infrastructure/base/cilium/release.yaml")"

# Cilium's operator only enables Gateway API if these CRDs exist when it starts.
CRDS="https://raw.githubusercontent.com/kubernetes-sigs/gateway-api/${GATEWAY_API_VERSION}/config/crd/standard"
for crd in gatewayclasses gateways httproutes referencegrants grpcroutes backendtlspolicies tlsroutes; do
  kubectl --context "${CONTEXT}" apply --server-side -f "${CRDS}/gateway.networking.k8s.io_${crd}.yaml"
done

# Cilium reaches the API server by the server node's IP, not k3d's load
# balancer name: Podman's DNS can lag at start. kube-create pins the IP; Flux
# reads it from this ConfigMap.
SERVER_IP="$(kubectl --context "${CONTEXT}" get nodes -l node-role.kubernetes.io/control-plane \
  -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')"
kubectl --context "${CONTEXT}" create namespace flux-system --dry-run=client -o yaml |
  kubectl --context "${CONTEXT}" apply -f -
kubectl --context "${CONTEXT}" -n flux-system create configmap cluster-vars \
  --from-literal=K8S_SERVICE_HOST="${SERVER_IP}" --dry-run=client -o yaml |
  kubectl --context "${CONTEXT}" apply -f -

# The same values Flux merges: its two ConfigMaps, base then cluster.
VALUES="$(mktemp -d)"
trap 'rm -rf "${VALUES}"' EXIT
for layer in base "${CLUSTER}"; do
  yq '.data["values.yaml"]' "${ROOT}/infrastructure/${layer}/cilium/values.yaml" >"${VALUES}/${layer}.yaml"
done

# The ServiceMonitors need the monitoring CRDs, which Flux installs later.
# Flux turns them back on.
NO_MONITORS=()
if ! kubectl --context "${CONTEXT}" get crd servicemonitors.monitoring.coreos.com >/dev/null 2>&1; then
  NO_MONITORS=(
    --set hubble.metrics.serviceMonitor.enabled=false
    --set prometheus.serviceMonitor.enabled=false
    --set operator.prometheus.serviceMonitor.enabled=false
  )
fi

helm repo add cilium https://helm.cilium.io >/dev/null
helm repo update cilium >/dev/null

helm upgrade --install cilium cilium/cilium \
  --kube-context "${CONTEXT}" \
  --version "${CILIUM_VERSION}" \
  --namespace kube-system \
  --values "${VALUES}/base.yaml" \
  --values "${VALUES}/${CLUSTER}.yaml" \
  --set k8sServiceHost="${SERVER_IP}" \
  ${NO_MONITORS[@]+"${NO_MONITORS[@]}"}

cilium status --context "${CONTEXT}" --wait --wait-duration 10m
kubectl --context "${CONTEXT}" wait --for=condition=Ready nodes --all --timeout=5m
kubectl --context "${CONTEXT}" apply -f "${HERE}/lb-ipam.yaml"

"${HERE}/dns/tsig-secret.sh" "${CLUSTER}"
kubectl --context "${CONTEXT}" apply -f "${HERE}/dns/bind.yaml" -f "${HERE}/dns/coredns-custom.yaml"
