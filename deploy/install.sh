#!/usr/bin/env bash
set -euo pipefail

die() { echo "$*" >&2; exit 1; }
kube() { kubectl --context "$context" -n "$ns" "$@"; }

sync_images() {
  REGISTRY="$registry" yq -er '.release.images[] |
    ["ocidir://images/oci@" + .digest, strenv(REGISTRY) + "/" + .repository + ":" + .tag] | .[]' release.yaml |
    xargs -n 2 -P 4 regctl image copy
}

apply() { "${hf[@]}" apply --skip-diff-on-install --suppress-secrets; }

install_deps() {
  "${hf[@]}" template --skip-tests >/dev/null
  sync_images
  apply
  # Keep cluster name in sync with deps.yaml.gotmpl (fullnameOverride) and charts/backend/values.yaml (dbSecret.name).
  kube wait --for=condition=Ready cluster.postgresql.cnpg.io/demo-pg --timeout=600s >/dev/null
}

install_app() {
  local rendered cfg secret db_secret db_key db_json existing backend key
  rendered=$("${hf[@]}" template --skip-tests)
  cfg=$(yq ea -er 'select(.kind == "Deployment" and .metadata.name == "backend")
    | .spec.template.spec.containers[] | select(.name == "backend")
    | .env | map({"key": .name, "value": .valueFrom.secretKeyRef}) | from_entries
    | [.SECRET_KEY.name, .DB_URL.name, .DB_URL.key] | @tsv' <<<"$rendered")
  IFS=$'\t' read -r secret db_secret db_key <<<"$cfg"

  db_json=$(kube get "secret/$db_secret" --ignore-not-found -o json)
  [[ -n $db_json ]] && KEY="$db_key" yq -e '(.data[strenv(KEY)] | length) > 0' <<<"$db_json" >/dev/null ||
    die "Secret '$db_secret' with key '$db_key' is missing in '$ns'; install deps package first"

  existing=$(kube get "secret/$secret" --ignore-not-found -o name)
  if [[ -z $existing ]]; then
    backend=$(kube get deployment/backend --ignore-not-found -o name)
    [[ -z $backend ]] || die "Deployment 'backend' exists but Secret '$secret' is missing; restore '$secret' from backup"
  fi

  sync_images
  if [[ -z $existing ]]; then
    key=$(od -An -N 32 -tx1 /dev/urandom | tr -d '[:space:]')
    printf 'SECRET_KEY=%s\n' "$key" | kube create secret generic "$secret" --from-env-file=/dev/stdin
  fi
  apply
}

[[ $# -eq 2 && ($1 == -f || $1 == --file) && -f $2 ]] || die "Usage: $0 -f /path/to/site.yaml"
site=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
cd "$(dirname "$0")"

export PATH="$PWD/bin:$PATH" HELM_PLUGINS="$PWD/plugins"
bin/yq --version >/dev/null 2>&1 || die "Bundle binaries cannot run on $(uname -sm)"

registry=$(yq -r '.registry' "$site")
host=$(regctl ref "$registry/probe" --format '{{.Registry}}' 2>/dev/null) ||
  die "Invalid registry (expected host[:port]/project)"
[[ $registry == */* && $host == "${registry%%/*}" ]] ||
  die "Invalid registry (use a qualified hostname, host:port or localhost)"

context=$(kubectl config current-context)
ns=$(yq -er '.namespace // "honey"' "$site")
hf=(
  helmfile --kube-context "$context" --skip-deps -f helmfile.yaml.gotmpl
  --state-values-file "$site" --state-values-set-string "namespace=$ns"
)
bundle=$(yq -er '.release.bundle' release.yaml)
case "$bundle" in
  deps) install_deps ;;
  app)  install_app ;;
  *)    die "Unsupported bundle type: $bundle" ;;
esac
