#!/usr/bin/env bash
# Offline check of what Flux would apply: build every Kustomization in
# clusters/dev with its own postBuild variables, then validate the result
# against Kubernetes and CRD schemas. Then check what Flux doesn't build, that
# each HelmRelease's values ConfigMaps exist, and that no Secret is in plain
# text. Chart output and the values themselves aren't checked.
set -euo pipefail
cd "$(dirname "$0")/.."

# CRDs-catalog has no releases; pinned to a commit of main.
catalog='https://raw.githubusercontent.com/datreeio/CRDs-catalog/a156431e79b70bc42c4a280a90abc1d5f1045e69/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
status=0

for file in clusters/dev/*.yaml; do
  for ks in $(yq -N 'select(.kind == "Kustomization") | .metadata.name + ":" + .spec.path' "$file"); do
    name="${ks%%:*}"
    ks_path="${ks#*:}"
    echo "== $name ($ks_path)"
    if ! flux build kustomization "$name" --path "$ks_path" \
      --kustomization-file "$file" --dry-run >"$out/$name.yaml"; then
      status=1
      continue
    fi
    kubeconform -strict -summary \
      -schema-location default -schema-location "$catalog" \
      "$out/$name.yaml" || status=1
  done
done

echo "== clusters/dev and overlays/local"
kubeconform -strict -summary \
  -schema-location default -schema-location "$catalog" \
  clusters/dev overlays/local || status=1

echo "== values ConfigMaps"
yq -N 'select(.kind == "ConfigMap") | .metadata.namespace + "/" + .metadata.name' "$out"/*.yaml >"$out/configmaps"
for ref in $(yq -N 'select(.kind == "HelmRelease") | .metadata.namespace as $ns |
  .spec.valuesFrom[] | select(.kind == "ConfigMap" and .optional != true) | $ns + "/" + .name' "$out"/*.yaml); do
  grep -qxF "$ref" "$out/configmaps" || { echo "no ConfigMap $ref" && status=1; }
done

# git-signers holds public keys, and Flux needs it before it can decrypt.
echo "== plaintext Secrets"
while IFS= read -r file; do
  [[ "$file" == infrastructure/dev-config/flux/git-signers.yaml ]] && continue
  [[ -z "$(yq -N 'select(.kind == "Secret" and .sops == null) | .metadata.name' "$file")" ]] ||
    { echo "Secret in plain text: $file" && status=1; }
done < <(git ls-files '*.yaml' '*.yml')

echo "== scripts"
while IFS= read -r file; do
  bash -n "$file" || status=1
done < <(git ls-files '*.sh')

exit "$status"
