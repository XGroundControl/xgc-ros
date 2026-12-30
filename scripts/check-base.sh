#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -m)" == x86_64 ]]
inspector=quay.io/skopeo/stable@sha256:a5032a59f55ac82e2b5c9e9a8223a5249a31e82ae51f74d63ff356ccbed1adee
[[ -z "${INSPECTOR:-}" || "$INSPECTOR" == "$inspector" ]] || exit 2
inspect_manifest() {
  docker run --rm --platform linux/amd64 --read-only --cap-drop ALL --security-opt no-new-privileges \
    --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m -e HOME=/tmp "$inspector" inspect --raw "docker://$1"
}
inspect_manifest "$(python3 -B scripts/recipe.py base)" | python3 -B scripts/recipe.py index
for arch in amd64 arm64; do
  image="$(python3 -B scripts/recipe.py image --arch "$arch")"
  inspect_manifest "$image" | python3 -B scripts/recipe.py manifest --arch "$arch"
done
