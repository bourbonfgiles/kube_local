#!/usr/bin/env bash
# Creates the TSIG key BIND accepts updates with. Re-running leaves an existing
# key alone. A new cluster takes the key ExternalDNS has in Git (SOPS), so the
# two agree after a rebuild; without one that decrypts, it makes a new key.
set -euo pipefail

CLUSTER="${1:-dev}"
CONTEXT="k3d-${CLUSTER}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
SOPS_FILE="${ROOT}/secrets/${CLUSTER}/external-dns-tsig.yaml"
k() { kubectl --context "${CONTEXT}" "$@"; }

from_git() {
  [[ -f "${SOPS_FILE}" ]] && command -v sops >/dev/null || return 1
  sops --config "${ROOT}/.sops.yaml" decrypt --extract '["data"]["secret"]' "${SOPS_FILE}" 2>/dev/null | base64 -d
}

if k -n dns get secret externaldns-tsig >/dev/null 2>&1; then
  SECRET="$(k -n dns get secret externaldns-tsig -o jsonpath='{.data.secret}' | base64 -d)"
elif SECRET="$(from_git)" && [[ -n "${SECRET}" ]]; then
  echo "TSIG key from ${SOPS_FILE#"${ROOT}/"}"
else
  echo "TSIG key: none in Git that sops can decrypt; making a new one" >&2
  SECRET="$(openssl rand -base64 32)"
fi

k create namespace dns --dry-run=client -o yaml | k apply -f - >/dev/null
k -n dns create secret generic externaldns-tsig \
  --from-literal=secret="${SECRET}" \
  --from-literal=tsig.key="key \"externaldns\" { algorithm hmac-sha256; secret \"${SECRET}\"; };" \
  --dry-run=client -o yaml | k apply -f -
