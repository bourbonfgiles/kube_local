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
  --set k8sServiceHost="${CONTEXT}-serverlb" \
  ${NO_MONITORS[@]+"${NO_MONITORS[@]}"}

cilium status --context "${CONTEXT}" --wait --wait-duration 10m
kubectl --context "${CONTEXT}" wait --for=condition=Ready nodes --all --timeout=5m
kubectl --context "${CONTEXT}" apply -f "${HERE}/lb-ipam.yaml"

"${HERE}/dns/tsig-secret.sh" "${CLUSTER}"
kubectl --context "${CONTEXT}" apply -f "${HERE}/dns/bind.yaml" -f "${HERE}/dns/coredns-custom.yaml"
