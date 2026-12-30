#!/usr/bin/env bash
# Build this ROS distribution from source.
# Sources land in ./src inside the git checkout. The checkout can live anywhere.
# The install prefix is /opt/ros/<distro>. The script does not edit shell startup files.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

DISTRO="$(tr -d '[:space:]' < "$ROOT/DISTRO")"
PREFIX="/opt/ros/${DISTRO}"
MAX_JOBS=16
[[ "$DISTRO" == noetic ]] || exit 2

log() { printf '%s\n' "$*"; }
die() { printf '%s\n' "$*" >&2; exit 1; }

# Every dialect runs mavgen into the same include/v1.0 and include/v2.0 trees.
# A parallel build interleaves those writes and installs torn headers.
serialize_mavgen() {
  local mavlink_cmake="$ROOT/src/mavlink/CMakeLists.txt"
  if [[ -f "$mavlink_cmake" ]] && ! grep -q 'mavgen.lock' "$mavlink_cmake"; then
    log "Serializing mavlink header generation. Parallel mavgen writes the same headers."
    sed -i 's#${Python_EXECUTABLE} ${mavgen_path}#/usr/bin/flock ${CMAKE_BINARY_DIR}/mavgen.lock ${Python_EXECUTABLE} ${mavgen_path}#' "$mavlink_cmake"
  fi
}

job_count() {
  local jobs="${ROS_BUILD_JOBS:-$MAX_JOBS}"
  local host
  [[ "$jobs" =~ ^[0-9]+$ ]] || die "ROS_BUILD_JOBS must be a positive integer"
  if (( jobs < 1 )); then
    die "ROS_BUILD_JOBS must be a positive integer"
  fi
  if (( jobs > MAX_JOBS )); then
    log "Clamping build parallelism to ${MAX_JOBS}" >&2
    jobs=$MAX_JOBS
  fi
  host="$(nproc)"
  if (( jobs > host )); then
    jobs=$host
  fi
  printf '%s\n' "$jobs"
}

require_ubuntu() {
  # shellcheck disable=SC1091
  . /etc/os-release
  if [[ "${VERSION_ID:-}" != "24.04" ]]; then
    die "This branch builds on Ubuntu 24.04. This machine is ${PRETTY_NAME:-unknown}."
  fi
}

require_clean_shell() {
  if [[ -n "${ROS_DISTRO:-}" ]]; then
    die "This shell already has ROS_DISTRO=${ROS_DISTRO}. Open a clean shell before building."
  fi
}

cmd_build() {
  require_clean_shell
  local jobs
  jobs="$(job_count)"
  export CMAKE_BUILD_PARALLEL_LEVEL="$jobs"
  export MAKEFLAGS="-j${jobs}"
  [[ -d "$PREFIX" && -w "$PREFIX" ]] || die "Writable isolated prefix required"
  log "Building ${DISTRO} into ${PREFIX} with at most ${jobs} cores."
  if [[ "$DISTRO" == "noetic" ]]; then
    [[ -x "$ROOT/src/catkin/bin/catkin_make_isolated" ]] || die "catkin is not in src/. Run ./bootstrap.sh fetch first."
    # vrpn has no package.xml, so catkin will not build it. Upstream VRPN
    # also does not install a CMake package. vrpn_client_ros uses the client
    # library, libquat, and pthread.
    vrpn_config="$PREFIX/lib/cmake/vrpn/VRPNConfig.cmake"
    if [[ ! -f "$vrpn_config" && ! -f "$PREFIX/share/vrpn/cmake/vrpn-config.cmake" && ! -f "$PREFIX/lib/libvrpn.a" ]]; then
      log "Building VRPN into ${PREFIX}."
      cmake -S "$ROOT/src/vrpn" -B "$ROOT/build/vrpn" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$PREFIX" \
        -DBUILD_TESTING=OFF
      cmake --build "$ROOT/build/vrpn" -j "$jobs"
      cmake --install "$ROOT/build/vrpn"
    fi
    if [[ ! -f "$vrpn_config" && -f "$PREFIX/lib/libvrpn.a" && -f "$PREFIX/lib/libquat.a" ]]; then
      log "Writing VRPNConfig.cmake into ${PREFIX}."
      mkdir -p "$(dirname "$vrpn_config")"
      cat > "$vrpn_config" << 'EOF'
get_filename_component(_vrpn_prefix "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)
set(VRPN_FOUND TRUE)
set(VRPN_INCLUDE_DIR "${_vrpn_prefix}/include")
set(VRPN_INCLUDE_DIRS "${VRPN_INCLUDE_DIR}")
set(VRPN_LIBRARY "${_vrpn_prefix}/lib/libvrpn.a")
set(VRPN_LIBRARIES
  "${_vrpn_prefix}/lib/libvrpn.a"
  "${_vrpn_prefix}/lib/libquat.a"
  pthread)
EOF
    fi
    # mavlink defaults to Python 2 when this is unset. Noetic is Python 3.
    export ROS_PYTHON_VERSION=3
    # octomap 1.9.8 compiles with -Werror. GCC 13 deprecates std::iterator.
    octomap_flags="$ROOT/src/octomap/octomap/CMakeModules/CompilerSettings.cmake"
    if [[ -f "$octomap_flags" ]] && grep -q ' -Werror ' "$octomap_flags"; then
      log "Dropping -Werror from octomap so GCC 13 deprecation warnings do not fail the build."
      sed -i 's/ -Werror / -Wno-error /' "$octomap_flags"
    fi
    serialize_mavgen
    python3 -B "$ROOT/scripts/noetic-integration.py"
    python3 -B "$ROOT/scripts/select-noetic.py" check "$ROOT/src"
    "$ROOT/src/catkin/bin/catkin_make_isolated" \
      --install \
      --install-space "$PREFIX" \
      -j"$jobs" \
      -DCMAKE_BUILD_TYPE=Release \
      -DCATKIN_ENABLE_TESTING=OFF \
      -DPYTHON_EXECUTABLE=/usr/bin/python3
    python3 -B "$ROOT/scripts/noetic-integration.py" --restore-after-install "$PREFIX"
  else
    die "Expected Noetic"
  fi
}

cmd_smoke() {
  [[ -f "$PREFIX/setup.bash" ]] || die "${PREFIX}/setup.bash was not produced."
  bash --noprofile --norc -c '
    set -eu
    set +u
    # shellcheck disable=SC1090
    source "$1"
    distro=$2
    if [[ "$distro" == noetic ]]; then
      test "$(rosversion -d)" = noetic
      rospack find mavros >/dev/null
      rospack find vrpn_client_ros >/dev/null
      rospack find cv_bridge >/dev/null
      rospack find pcl_ros >/dev/null
    fi
  ' bash "$PREFIX/setup.bash" "$DISTRO"
}

case "${1:-package}" in
  package) exec bash .xgc2/scripts/build.sh --local ;;
  ci-fetch)
    require_ubuntu
    python3 -B scripts/noetic-sources.py fetch --src src --online
    ./gazebo/bootstrap.sh fetch
    ;;
  ci-build)
    require_ubuntu
    python3 -B scripts/noetic-sources.py licenses --src src --output /work/ros-notices
    python3 -B scripts/noetic-assets.py prepare --src src --output /work/ros-assets
    python3 -B tests/assets.py --src src --review /work/ros-assets
    python3 -B scripts/noetic-declarations.py --ros /work/ros-notices
    python3 -B scripts/select-noetic.py select "$ROOT/src"
    cmd_build
    python3 -B scripts/select-noetic.py installed "$PREFIX"
    cmd_smoke
    ;;
  *) die "Usage: ./bootstrap.sh package" ;;
esac
