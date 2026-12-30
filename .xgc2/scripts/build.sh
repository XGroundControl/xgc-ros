#!/usr/bin/env bash
# Isolated component build or native package assembly. No production credentials.
set -euo pipefail
cd "$(dirname "$0")/../.."
export LC_ALL=C
umask 022
local_build=false
if [[ ${1:-} == --local && $# -le 2 ]]; then
  case "${2:-all}" in all|ros|gazebo) part="${2:-all}" ;; *) exit 2 ;; esac
  local_build=true
  TARGET_ARCH="$(dpkg --print-architecture)"
  RUNNER_TEMP="${TMPDIR:-/tmp}"
  XGC2_EXPECTED_VERSION=""
  XGC2_PREPARE_ACTION=check
  GITHUB_EVENT_NAME=local
  GITHUB_SHA=""
elif [[ "$#" != 0 ]]; then
  exit 2
fi
if [[ "$local_build" = false ]]; then
  case "$XGC_NOETIC_PART" in ros|gazebo|join) part="$XGC_NOETIC_PART" ;; *) exit 2 ;; esac
  test -z "$(git status --porcelain --untracked-files=normal)"
  test "$GITHUB_SHA" = "$(git rev-parse HEAD)"
  test "$GITHUB_SHA" = "$XGC2_EXPECTED_SOURCE_SHA"
  test "$(git rev-parse HEAD:gazebo)" = "$(git -C gazebo rev-parse HEAD)"
  test "$(python3 -B scripts/recipe.py gazebo)" = "$(git rev-parse HEAD:gazebo)"
  test "$GITHUB_REPOSITORY" = XGroundControl/xgc-ros
  test "$GITHUB_REPOSITORY_ID" = 1517909910
  if [[ "$GITHUB_EVENT_NAME" != pull_request ]]; then
    test "$GITHUB_ACTOR_ID" = 375188592
    test "$GITHUB_ACTOR" = 'xgroundcontrol-releases[bot]'
    test "$GITHUB_TRIGGERING_ACTOR" = "$GITHUB_ACTOR"
  fi
fi
export TARGET_ARCH
test "$(dpkg --print-architecture)" = "$TARGET_ARCH"

case "$GITHUB_EVENT_NAME/$XGC2_PREPARE_ACTION" in
  pull_request/check|local/check) ;;
  push/release|workflow_dispatch/release|workflow_dispatch/compatibility-verify)
    test "$GITHUB_REF" = refs/heads/main ;;
  *) echo "Unexpected event or action" >&2; exit 2 ;;
esac
if [[ "$GITHUB_EVENT_NAME" = workflow_dispatch ]]; then
  test -n "$XGC2_EXPECTED_VERSION"
  if [[ -n "$XGC2_DEPENDENCY_SET_DIGEST" ]]; then
    [[ "$XGC2_DEPENDENCY_SET_DIGEST" =~ ^[0-9a-f]{64}$ ]]
  fi
  if [[ -n "$XGC2_APT_OVERLAY_URL" ]]; then
    echo "Noetic has no XGC package prerequisites. Review the dependency graph before using an overlay." >&2
    exit 2
  fi
fi
version="$(awk '/^version: / {print $2}' .xgc2/product.yml)"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+-[0-9]+$ ]]
test -z "$XGC2_EXPECTED_VERSION" || test "$XGC2_EXPECTED_VERSION" = "$version"
deb_version="${version}~noble"
test "$(awk '/^    noble: / {print $2}' .xgc2/product.yml)" = "$deb_version"
case "$TARGET_ARCH:$(uname -m)" in
  amd64:x86_64|arm64:aarch64) ;;
  *) echo "Use a native Ubuntu builder" >&2; exit 2 ;;
esac
test ! -e debs && test ! -e .ci/build-manifests || { echo "Use a clean output directory" >&2; exit 1; }
scratch="$(mktemp -d "$RUNNER_TEMP/noetic.XXXXXXXX")"
trap 'rm -rf -- "$scratch"' EXIT
mkdir "$scratch/tree"
if [[ -e .git ]]; then
  test -z "$(git status --porcelain --untracked-files=normal)"
  test "$(git rev-parse HEAD:gazebo)" = "$(git -C gazebo rev-parse HEAD)"
  git archive HEAD | tar -C "$scratch/tree" -xf -
  mkdir -p "$scratch/tree/gazebo"
  git -C gazebo archive HEAD | tar -C "$scratch/tree/gazebo" -xf -
  epoch="$(git log -1 --format=%ct)"
else
  test "$local_build" = true
  python3 -B scripts/archive.py copy "$scratch/tree"
  epoch="$(stat -c %Y DISTRO)"
fi
index="$(python3 -B scripts/recipe.py base)"
runtime="$(python3 -B scripts/recipe.py image --arch "$TARGET_ARCH")"
python3 -B scripts/recipe.py context --out "$scratch/context"
docker buildx imagetools inspect --raw "$index" | python3 -B scripts/recipe.py index
docker pull --platform "linux/$TARGET_ARCH" "$runtime"
docker build --pull=false --platform "linux/$TARGET_ARCH" --build-arg "BASE=$runtime" \
  --iidfile "$scratch/builder-id" "$scratch/context"
builder="$(cat "$scratch/builder-id")"
[[ "$builder" =~ ^sha256:[0-9a-f]{64}$ ]]
test "$(docker image inspect --format '{{.Architecture}}' "$builder")" = "$TARGET_ARCH"
options=(--init --rm --pull=never --platform "linux/$TARGET_ARCH"
         --security-opt no-new-privileges --user "$(id -u):$(id -g)" --cap-drop=ALL
         -e HOME=/builder -e USER=builder -e LOGNAME=builder
         -e ROS_BUILD_JOBS=4 -e GAZEBO_BUILD_JOBS=4 -e XGC2_DEB_VERSION="$deb_version"
         -e SOURCE_DATE_EPOCH="$epoch" -e TARGET_ARCH
         -w /work)
export XGC2_DEB_VERSION="$deb_version"
mkdir "$scratch/parts"
# Both native components install under the same absolute path. Each has a
# separate bind mount, source export and home, including for a local build.
build_component() {
  local name="$1" base="$scratch/$1"
  mkdir "$base" "$base/home" "$base/prefix"
  cp -a "$scratch/tree" "$base/work"
  local -a mounts=(-v "$base/work:/work" -v "$base/home:/builder" -v "$base/prefix:/opt/ros/noetic")
  docker run "${options[@]}" "${mounts[@]}" -e "COMPONENT=$name" "$builder" bash -euo pipefail -c '
    test "$(dpkg --print-architecture)" = "$TARGET_ARCH"
    cmp apt-host.txt /usr/local/share/noetic-inputs/ros.txt
    cmp gazebo/apt-host.txt /usr/local/share/noetic-inputs/gazebo.txt
    case "$COMPONENT" in
      ros) ./bootstrap.sh ci-fetch ;;
      gazebo) ./gazebo/bootstrap.sh fetch ;;
    esac
  '
  docker run "${options[@]}" "${mounts[@]}" --network none -e "COMPONENT=$name" "$builder" bash -euo pipefail -c '
    case "$COMPONENT" in
      ros)
        python3 -B scripts/noetic-sources.py check
        python3 -B -m unittest discover -s tests
        ./bootstrap.sh ci-build
        rm -rf -- /work/src /work/build /work/build_isolated /work/devel_isolated ;;
      gazebo)
        export XGC_GAZEBO_PREFIX=/opt/ros/noetic/opt/gazebo
        python3 -B gazebo/tools/collect_notices.py --source-root /work/gazebo/gazebo/src --output /work/gazebo-notices
        ./gazebo/bootstrap.sh build
        ./gazebo/bootstrap.sh headless
        rm -rf -- /work/gazebo/gazebo
        test -x "$XGC_GAZEBO_PREFIX/bin/gzserver" ;;
    esac
    ./scripts/package-deb.sh "$COMPONENT"
  '
  python3 -IB scripts/noetic-part.py stage "$name" "$base/work/part/pkg" "$scratch/parts/$name"
  rm -rf -- "$base"
}

case "$part" in
  ros|gazebo)
    build_component "$part"
    if [[ "$local_build" = false ]]; then
      python3 -IB scripts/noetic-part.py pack "$part" "$scratch/parts/$part" "$RUNNER_TEMP/noetic-part"
    fi
    exit 0 ;;
  all)
    build_component ros
    build_component gazebo ;;
  join)
    for name in ros gazebo; do
      python3 -IB scripts/noetic-part.py unpack "$name" "$RUNNER_TEMP/noetic-input/$name" "$scratch/parts/$name"
    done ;;
esac
mkdir "$scratch/home"
docker run "${options[@]}" --network none -v "$scratch/tree:/work" -v "$scratch/home:/builder" \
  -v "$scratch/parts:/parts:ro" "$builder" bash -euo pipefail -c '
  test "$(dpkg --print-architecture)" = "$TARGET_ARCH"
  ./scripts/package-deb.sh assemble
  python3 -B scripts/geodata.py check-package --deb /work/dist/*.deb
  python3 -B scripts/noetic-assets.py verify --review /parts/ros/doc/ros-assets --deb /work/dist/*.deb
'
mkdir debs
name="xgc-ros-noetic_${deb_version}_${TARGET_ARCH}.deb"
test -f "$scratch/tree/dist/$name" && test ! -L "$scratch/tree/dist/$name"
install -m0644 "$scratch/tree/dist/$name" "debs/$name"
test "$(dpkg-deb -f "debs/$name" Package)" = xgc-ros-noetic
test "$(dpkg-deb -f "debs/$name" Version)" = "$deb_version"
test "$(dpkg-deb -f "debs/$name" Architecture)" = "$TARGET_ARCH"
# Fetch dependencies into disposable Docker volumes. Installation, package
# scripts, ROS and Gazebo probes then run in a fresh, offline container.
volumes=()
finish() {
  for volume in "${volumes[@]}"; do docker volume rm "$volume" >/dev/null; done
  rm -rf -- "$scratch"
}
trap finish EXIT
volumes+=("$(docker volume create)")
volumes+=("$(docker volume create)")
# This SDK cache stays outside the runtime archive directory until the
# clean installation and runtime checks have passed.
docker run --rm --network none --pull=never -v "${volumes[1]}:/out" "$builder" bash -ec '
  mkdir -p /out/sdk/partial
  cp /usr/local/share/noetic-sdk-cache/*.deb /out/sdk/
'
cold=(--rm --init --pull=never --platform "linux/$TARGET_ARCH"
      -v "${volumes[0]}:/var/lib/apt/lists" -v "${volumes[1]}:/var/cache/apt/archives"
      -v "$PWD/debs:/debs:ro" -v "$PWD/.github/scripts:/test:ro"
      -v "$PWD/scripts/select-noetic.py:/checks/select-noetic.py:ro"
      -v "$PWD/scripts/noetic-sources.py:/checks/noetic-sources.py:ro"
      -e TARGET_ARCH -e XGC2_DEB_VERSION="$deb_version"
      -e GAZEBO_EXPECTED_VERSION="$(cat gazebo/VERSION)")
docker run "${cold[@]}" "$runtime" bash -euo pipefail -c '
  apt-get update -o APT::Update::Error-Mode=any
  apt-get install --download-only --no-install-recommends --no-remove -y /debs/*.deb
'
docker run "${cold[@]}" --network none "$runtime" bash /test/check-install.sh

if [[ "$local_build" = true ]]; then
  sha256sum "debs/$name"
  exit 0
fi
mkdir -p .ci/build-manifests
python3 .xgc2/scripts/xgc2_artifact_manifest.py build \
  --deb-dir debs --output-dir .ci/build-manifests \
  --product xgc-ros-noetic --product-version "$version" \
  --distribution noble --architecture "$TARGET_ARCH" \
  --source-sha "$GITHUB_SHA" --ci-run-id "$GITHUB_RUN_ID" \
  --ci-workflow "$GITHUB_WORKFLOW" --ci-workflow-ref "$GITHUB_WORKFLOW_REF"
