#!/usr/bin/env bash
# Package /opt/ros/noetic into dist/xgc-ros-noetic_<version>_<arch>.deb.
# The Focal metapackage with this role is ros-noetic-desktop-full. Noble has no such package.
set -euo pipefail
# Keep generated package directories traversable even with a private CI umask.
umask 022

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREFIX="/opt/ros/noetic"
version="${XGC2_DEB_VERSION:-}"

if [[ "$version" != "$(awk '/^version: / {print $2}' "$ROOT/.xgc2/product.yml")~noble" ]]; then
  echo "Expected the reviewed Noble revision" >&2
  exit 1
fi
arch="$(dpkg --print-architecture)"
[[ "$arch" = amd64 || "$arch" = arm64 ]] && [[ "$arch" = "$TARGET_ARCH" ]] || exit 2
[[ ! -e "$PREFIX/share/GeographicLib" && ! -L "$PREFIX/share/GeographicLib" ]] || exit 2

# No unreviewed desktop, test or example assets may leave a component runner.
# The two prefix trees meet only in a clean, offline assembly container.
case "${1:-}" in
  ros|gazebo)
    pkg="$ROOT/part/pkg"
    mkdir "$ROOT/part"
    doc="$pkg/usr/share/doc/xgc-ros-noetic"
    mkdir -p "$pkg/opt/ros" "$pkg/DEBIAN" "$doc"
    cp /usr/local/share/noetic-inputs/installed.tsv "$doc/build-packages.tsv"
    if [[ "$1" == gazebo ]]; then
      mkdir -p "$pkg/opt/ros/noetic/opt"
      cp -a "$PREFIX/opt/gazebo" "$pkg/opt/ros/noetic/opt/gazebo"
      python3 -B "$ROOT/gazebo/tools/stage_runtime.py" --prefix "$pkg/opt/ros/noetic/opt/gazebo" --report "$doc/runtime-assets.json"
      cp -a "$ROOT/gazebo-notices" "$doc/gazebo"
      cp "$ROOT/gazebo/LICENSE" "$ROOT/gazebo/NOTICE" "$doc/"
      exit 0
    fi
    test -f "$PREFIX/setup.bash"
    cp -a "$PREFIX" "$pkg/opt/ros/noetic"
    cp -a "$ROOT/ros-notices" "$doc/ros"
    cp "$ROOT/LICENSE" "$ROOT/NOTICE" "$doc/"
    python3 -B "$ROOT/scripts/runtime-compat.py" --prefix "$pkg/opt/ros/noetic"
    python3 -B "$ROOT/scripts/runtime-compat.py" --prefix "$pkg/opt/ros/noetic" --check
    test ! -L "$pkg/opt/ros/noetic/share/roslisp/s-xml-rpc/test"
    test "$(realpath -m "$pkg/opt/ros/noetic/share/roslisp/s-xml-rpc/test")" = "$pkg/opt/ros/noetic/share/roslisp/s-xml-rpc/test"
    rm -rf -- "$pkg/opt/ros/noetic/share/roslisp/s-xml-rpc/test"
    python3 -B "$ROOT/scripts/geodata.py" check-package --root "$pkg"
    python3 -B - "$ROOT/scripts" "$pkg" <<'PY_MEDIA'
import runpy
import sys
from pathlib import Path
runpy.run_path(str(Path(sys.argv[1]) / "noetic-assets.py"))["omit_examples"](Path(sys.argv[2]))
PY_MEDIA
    python3 -B "$ROOT/scripts/noetic-assets.py" verify --review "$ROOT/ros-assets" --prefix "$pkg/opt/ros/noetic"
    cp -R "$ROOT/ros-assets" "$doc/ros-assets"
    cat "$doc/ros-assets/ASSET_NOTICE" "$doc/ros-assets/LLGPL_NOTICE" >> "$doc/copyright"
    python3 -B "$ROOT/scripts/noetic-media.py" --prefix "$pkg/opt/ros/noetic" --review "$doc/ros-assets"
    cat "$doc/ros-assets/MEDIA_NOTICE" >> "$doc/copyright"
    python3 -B "$ROOT/scripts/select-noetic.py" installed "$pkg/opt/ros/noetic"
    python3 -B "$ROOT/scripts/noetic-declarations.py" --ros "$doc/ros" --dest "$doc/ros-declarations"
    printf '\n\n' >> "$doc/copyright"
    cat "$doc/ros-declarations/NOTICE" >> "$doc/copyright"
    for text in "$doc"/ros-declarations/{debian,release}/*.copyright; do
      printf '\n\n%s\n' "$(basename "$text")" >> "$doc/copyright"
      cat "$text" >> "$doc/copyright"
    done
    python3 -B "$ROOT/scripts/roslisp.py" stage --root "$pkg"
    exit 0 ;;
  assemble) ;;
  *) exit 2 ;;
esac

command -v dpkg-shlibdeps >/dev/null
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
pkg="$stage/pkg"
doc="$pkg/usr/share/doc/xgc-ros-noetic"
ros=/parts/ros/doc
gz=/parts/gazebo/doc
for part in "$ros" "$gz"; do
  cmp /usr/local/share/noetic-inputs/installed.tsv "$part/build-packages.tsv"
done
mkdir -p "$pkg/opt/ros" "$pkg/DEBIAN" "$doc"
cp -a /parts/ros/prefix "$pkg/opt/ros/noetic"
prefix="$pkg/opt/ros/noetic"
test -f "$prefix/setup.bash"
test ! -L "$prefix/opt" && test ! -e "$prefix/opt/gazebo" && test ! -L "$prefix/opt/gazebo"
mkdir -p "$prefix/opt"
cp -a /parts/gazebo/prefix "$prefix/opt/gazebo"
ln -s /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf "$prefix/opt/gazebo/share/gazebo-11/media/fonts/DejaVuSans.ttf"
test -x "$prefix/opt/gazebo/bin/gzserver"
python3 -B "$ROOT/scripts/notices.py" --ros "$ros/ros" --gazebo "$gz/gazebo" --dest "$doc"
cp "$gz/runtime-assets.json" "$doc/gazebo/"
cp -R "$ros/ros-assets" "$ros/ros-declarations" "$ros/roslisp" "$doc/"
cat "$ros/copyright" >> "$doc/copyright"
mkdir -p "$prefix/etc/catkin/profile.d"
cp "$ROOT/gazebo/prefix.sh" "$prefix/etc/catkin/profile.d/99-xgc-gazebo.sh"
cp "$ROOT/geodata.md" "$ROOT/packages.txt" "$ROOT/README.md" "$doc/"
python3 -B "$ROOT/scripts/roslisp.py" verify --root "$pkg"
python3 -B "$ROOT/scripts/runtime-compat.py" --prefix "$prefix" --check
python3 -B "$ROOT/scripts/select-noetic.py" installed "$prefix"
cp "$ROOT/.xgc2/product.yml" "$doc/product.yml"
cp /usr/local/share/noetic-inputs/installed.tsv "$doc/build-packages.tsv"

cat > "$pkg/usr/share/doc/xgc-ros-noetic/README" << 'EOF'
ROS 1 Noetic for Ubuntu 24.04.
Gazebo Classic includes a headless resource subset. The full GUI and
example assets are not supported. MAVROS model data is separate.
The selected packages exclude control_msgs, four_wheel_steering_msgs,
their downstream controllers and tests, and two desktop logos.
See packages.txt and README.md for the build profile.
The Python 2 mavftpfuse utility is excluded. The mavftp command is separate.
See geodata.md and copyright in this directory.

On Ubuntu 20.04 the upstream metapackage is ros-noetic-desktop-full.
Ubuntu 24.04 does not publish that package. This package installs the
selected Noetic packages into /opt/ros/noetic.

Gazebo Classic is at /opt/ros/noetic/opt/gazebo. It is not installed
into /usr. Sourcing the Noetic setup file adds that prefix to PATH
and to the CMake and pkg-config search paths.

Load it in a shell when needed:

  source /opt/ros/noetic/setup.bash

Do not add that line to a shell startup file.
EOF

python3 - "$ROOT/apt-host.txt" "$pkg" "$version" "$arch" "$stage" << 'PY'
import pathlib, subprocess, sys
apt_host, pkg, version, arch, stage = sys.argv[1:]
pkg = pathlib.Path(pkg)
stage = pathlib.Path(stage)
deny = {
    "build-essential", "cmake", "git", "curl", "wget", "ca-certificates",
    "lsb-release", "pkg-config", "python3-dev", "python3-venv", "python3-pip",
    "python3-wheel", "python3-packaging", "python3-nose",
    "python3-pytest", "vcstool", "geographiclib-tools", "google-mock",
    "graphviz", "qt5-qmake", "qtbase5-dev", "pyqt5-dev",
}
names = []
for raw in pathlib.Path(apt_host).read_text().splitlines():
    line = raw.split("#", 1)[0].strip()
    if not line:
        continue
    name = line.split()[0]
    if name in deny or "-dev" in name:
        continue
    names.append(name)
# rosfmt exposes <fmt/core.h> publicly. Ship the matching Ubuntu SDK through APT.
names.extend(["python3","fonts-dejavu-core","python3-psutil","libfmt-dev"])

libs = []
for path in (pkg / "opt/ros/noetic").rglob("*"):
    if path.is_symlink() or not path.is_file() or (".so" not in path.name and not (path.stat().st_mode & 0o111)):
        continue
    with path.open("rb") as stream:
        if stream.read(4) != b"\x7fELF":
            continue
    libs.append(str(path))
if not libs:
    sys.exit("No ELF files in the Noetic prefix.")
debdir = stage / "debian"
debdir.mkdir()
(debdir / "control").write_text(
    "Source: xgc-ros-noetic\n\nPackage: xgc-ros-noetic\nArchitecture: any\nDescription: placeholder\n scan\n")
libdirs = [pkg / "opt/ros/noetic/lib"]
gz_lib = pkg / "opt/ros/noetic/opt/gazebo/lib"
if gz_lib.is_dir():
    libdirs.append(gz_lib)
    for child in gz_lib.iterdir():
        if not child.is_dir():
            continue
        libdirs.append(child)
        plugins = child / "gazebo-11" / "plugins"
        if plugins.is_dir():
            libdirs.append(plugins)
proc = subprocess.run(
    ["dpkg-shlibdeps", "-O", "--ignore-missing-info",
     *[f"-l{path}" for path in libdirs], *libs],
    check=False, text=True, capture_output=True, cwd=stage)
(stage / "shlibdeps.err").write_text(proc.stderr)
text = proc.stdout.strip()
(stage / "shlibdeps.out").write_text(text + "\n")
marker = "shlibs:Depends="
if proc.returncode or marker not in text:
    sys.stderr.write(proc.stderr)
    sys.stderr.write("dpkg-shlibdeps did not report shared library dependencies.\n")
    sys.exit(1)
shlibs = [item.strip() for item in text.split(marker, 1)[1].split(",") if item.strip()]

seen = set()
depends = []
for item in [*shlibs, *names]:
    key = item.split("(", 1)[0].strip()
    if key == "xgc-ros-noetic" or key in seen:
        continue
    seen.add(key)
    depends.append(item)

installed = subprocess.check_output(["du", "-sk", str(pkg / "opt"), str(pkg / "usr")], text=True)
size = sum(int(line.split()[0]) for line in installed.splitlines())
control = f"""Package: xgc-ros-noetic
Conflicts: xgc2-ros-noetic
Replaces: xgc2-ros-noetic
Version: {version}
Architecture: {arch}
Maintainer: XGroundControl Maintainers <apt@xgroundcontrol.com>
Section: science
Priority: optional
Installed-Size: {size}
Depends: {", ".join(depends)}
Description: Selected ROS 1 Noetic packages with headless Gazebo Classic on Ubuntu 24.04
 This profile omits control_msgs and four_wheel_steering_msgs consumers.
 This package installs the selected Noetic packages into /opt/ros/noetic.
 Gazebo Classic uses a limited headless resource set under /opt/ros/noetic.
 Full Gazebo GUI assets, examples and GeographicLib data are excluded.
 Source /opt/ros/noetic/setup.bash to put that prefix on PATH.
 Source and the build scripts stay in https://github.com/XGroundControl/xgc-ros
"""
(pkg / "DEBIAN/control").write_text(control)
PY

out="$ROOT/dist/xgc-ros-noetic_${version}_${arch}.deb"
mkdir -p "$ROOT/dist"
test ! -e "$out" && test ! -L "$out" || { echo "Refusing to replace a package" >&2; exit 1; }
dpkg-deb --threads-max=2 --root-owner-group --build "$pkg" "$stage/built.deb"
( set -C; cat "$stage/built.deb" > "$out" )
printf '%s\n' "Wrote ${out}"
