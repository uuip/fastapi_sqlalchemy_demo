#!/usr/bin/env bash
set -euo pipefail

readonly RELEASE=fastapi-demo
readonly NAMESPACE=honey

cd "$(dirname "$0")/.."
version=${1:-$(yq -r '.version' deploy/chart/Chart.yaml)}
arch=$(docker version --format '{{.Server.Arch}}')
platform="linux/$arch"
name="$RELEASE-$version-linux-$arch"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export COPYFILE_DISABLE=1

helm lint deploy/chart
helm package deploy/chart --version "$version" --app-version "$version" -d "$work"
bundle="$work/$name"
mkdir -p "$bundle"/{charts,config,images}
mv "$work"/*.tgz "$bundle/charts/"
cp deploy/install.sh deploy/README.md "$bundle/"
cp deploy/values.example.yaml "$bundle/config/"

helm template "$RELEASE" "$bundle"/charts/*.tgz -n "$NAMESPACE" > "$work/rendered.yaml"
yq -N -r '.spec.template.spec | (.initContainers[]?, .containers[]?) | .image' "$work/rendered.yaml" |
    LC_ALL=C sort -u > "$bundle/images/images.txt"
backend=$(yq -er 'select(.kind == "Deployment" and .metadata.name == "backend") | .spec.template.spec.containers[0].image' "$work/rendered.yaml")
docker build --platform "$platform" -t "$backend" .
images=()
while IFS= read -r image; do
    if [[ "$image" != "$backend" ]]; then
        docker pull --platform "$platform" "$image"
    fi
    images+=("$image")
done < "$bundle/images/images.txt"
docker save --platform "$platform" -o "$bundle/images/images.tar" "${images[@]}"

(
    cd "$bundle"
    sha256sum README.md install.sh config/values.example.yaml charts/*.tgz images/* > SHA256SUMS
)
mkdir -p dist
tar -C "$work" -czf "dist/$name.tar.gz" "$name"
echo "dist/$name.tar.gz"
