#!/usr/bin/env bash
set -euo pipefail

readonly RELEASE=fastapi-demo
readonly NAMESPACE=honey

if [[ $# != 2 || $1 != -f ]]; then
    echo "Usage: $0 -f /path/to/values.yaml" >&2
    exit 1
fi
values=$2
[[ $values = /* ]] || values="$PWD/$values"
if [[ ! -f "$values" ]]; then
    echo "Values file not found: $values" >&2
    exit 1
fi

cd "$(dirname "$0")"
sha256sum -c SHA256SUMS
charts=(charts/*.tgz)
[[ ${#charts[@]} == 1 ]] || { echo "Expected exactly one chart" >&2; exit 1; }
chart=${charts[0]}

# Render first so values.schema.json validates the override file before touching Docker or Kubernetes.
rendered=$(helm template "$RELEASE" "$chart" -n "$NAMESPACE" -f "$values")
registry=$(yq -r '.registry // ""' "$values")
if [[ -z "$registry" ]]; then
    echo "Set registry to the internal registry address in values.yaml" >&2
    exit 1
fi

secret=$(yq -er 'select(.kind == "Job" and .metadata.name == "backend-migration") | .spec.template.spec.containers[].env[] | select(.name == "DB_URL") | .valueFrom.secretKeyRef.name' <<< "$rendered")
key_size=$(kubectl -n "$NAMESPACE" get secret "$secret" \
    -o go-template='{{if and .data.DB_URL .data.SECRET_KEY}}{{len (.data.SECRET_KEY | base64decode)}}{{end}}')
if [[ -z "$key_size" || "$key_size" -lt 32 ]]; then
    echo "Secret $secret requires DB_URL and a SECRET_KEY of at least 32 bytes" >&2
    exit 1
fi

# Do not let before-hook-creation interrupt a migration after a client timeout.
job=$(kubectl -n "$NAMESPACE" get job backend-migration --ignore-not-found -o json)
if [[ -n "$job" ]] && ! yq -e '.status.conditions[]? |
    select(.status == "True" and (.type == "Complete" or .type == "Failed"))' <<< "$job" >/dev/null; then
    echo "backend-migration has not finished" >&2
    exit 1
fi

docker load -i images/images.tar
while IFS= read -r image; do
    docker tag "$image" "$registry/$image"
    docker push "$registry/$image"
done < images/images.txt

helm upgrade --install "$RELEASE" "$chart" -n "$NAMESPACE" --reset-values -f "$values" --wait --timeout 10m
