#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
test "$(dpkg --print-architecture)" = "$TARGET_ARCH"
test "$(. /etc/os-release && echo "$VERSION_CODENAME")" = noble
test ! -e /opt/ros
deb=(/debs/*.deb)
test "${#deb[@]}" = 1
test "${deb[0]}" = "/debs/xgc-ros-noetic_${XGC2_DEB_VERSION}_${TARGET_ARCH}.deb"
test -f "${deb[0]}" && test ! -L "${deb[0]}"
test "$(dpkg-deb -f "${deb[0]}" Package)" = xgc-ros-noetic
test "$(dpkg-deb -f "${deb[0]}" Version)" = "$XGC2_DEB_VERSION"
test "$(dpkg-deb -f "${deb[0]}" Architecture)" = "$TARGET_ARCH"
dpkg-deb -f "${deb[0]}" Depends | tr ',' '\n' > /tmp/depends
for package in fonts-dejavu-core python3-netifaces python3-psutil python3-pycryptodome python3-setuptools sbcl libfmt-dev; do
  grep -Eq "^[[:space:]]*$package([[:space:]]|$)" /tmp/depends
done
apt-get install --no-install-recommends --no-remove -y "${deb[0]}"
python3 -IB /checks/select-noetic.py installed /opt/ros/noetic
test ! -e /opt/ros/noetic/share/qt_gui/resource/ros_org_vertical.png
test ! -e /opt/ros/noetic/share/rqt_gui/resource/rqt.png
test "$(dpkg-query -W -f='${db:Status-Status} ${Version}' xgc-ros-noetic)" = "installed $XGC2_DEB_VERSION"
test ! -e /opt/ros/jazzy
test ! -e /opt/ros/noetic/share/GeographicLib
test ! -e /opt/ros/noetic/share/roslisp/s-xml-rpc/test
test "$(dpkg-query -W -f='${Maintainer}' xgc-ros-noetic)" = 'XGroundControl Maintainers <apt@xgroundcontrol.com>'
test -s /usr/share/doc/xgc-ros-noetic/copyright
grep -qF 'SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0' /usr/share/doc/xgc-ros-noetic/copyright
grep -iqF 'SIL OPEN FONT LICENSE' /usr/share/doc/xgc-ros-noetic/copyright
grep -Fq 'ROS Noetic supplementary media notices' /usr/share/doc/xgc-ros-noetic/copyright
grep -Fq 'ROS Noetic package license declarations' /usr/share/doc/xgc-ros-noetic/copyright
test ! -e /opt/ros/noetic/share/roslisp/s-xml/test
test ! -L /opt/ros/noetic/share/roslisp/s-xml/test
test ! -L /opt/ros/noetic/share/roslisp/s-xml-rpc/test
grep -Fq 'Preamble to the Gnu Lesser General Public License' /usr/share/doc/xgc-ros-noetic/copyright
grep -Fq 'Version 2.1, February 1999' /usr/share/doc/xgc-ros-noetic/copyright
timeout -k 5s 60s /usr/bin/sbcl --noinform --no-sysinit --no-userinit --disable-debugger --script /test/roslisp-smoke.lisp
test ! -e /usr/bin/gz
test -z "$(dpkg --audit)"
apt-get check
timeout -k 3s 20s bash -eo pipefail -s <<'DIAGNOSTICS'
source /opt/ros/noetic/setup.bash
test ! -e /opt/ros/noetic/lib/mavros_extras/mavftpfuse
test ! -L /opt/ros/noetic/lib/mavros_extras/mavftpfuse
python3 -B /test/check-python.py
python3 -B - <<'PYTHON'
from diagnostic_common_diagnostics import cpu_monitor, ram_monitor
from rqt_top.node_info import NodeInfo
print("PASS Noetic process and resource monitors")
PYTHON
DIAGNOSTICS
timeout -k 10s 100s bash /test/check-noetic-runtime.sh
if command -v gz;then echo 'Classic unexpectedly present in default shell';exit 8;fi
timeout -k 12s 95s bash -eo pipefail -s <<'WORLD'
source /opt/ros/noetic/setup.bash
set -u
test "$(command -v gz)" = /opt/ros/noetic/opt/gazebo/bin/gz
test "$(command -v gzserver)" = /opt/ros/noetic/opt/gazebo/bin/gzserver
ver=0
gzserver --version >/tmp/gz-version 2>&1||ver=$?
echo "gzserver --version exit $ver"
grep -F "version $GAZEBO_EXPECTED_VERSION" /tmp/gz-version
export GAZEBO_MASTER_URI=http://127.0.0.1:11345 GAZEBO_IP=127.0.0.1 GAZEBO_MODEL_DATABASE_URI="" DISPLAY=""
export HOME=$(mktemp -d)
cat >"$HOME/xgc.world" <<'SDF'
<sdf version="1.6"><world name="xgc_empty"><physics type="ode" name="offline"><real_time_update_rate>100</real_time_update_rate><max_step_size>0.01</max_step_size></physics></world></sdf>
SDF
gzserver --verbose "$HOME/xgc.world" >"$HOME/gz.log" 2>&1 &
p=$!
down() {
 code=$?;trap - EXIT
 if [[ "$code" -ne 0 ]];then tail -25 "$HOME/gz.log";tail -12 "$HOME/topics" 2>/dev/null||:;tail -8 "$HOME/stats" 2>/dev/null ||:;fi
 kill -INT "$p" 2>/dev/null ||:
 for _ in $(seq 1 25);do kill -0 "$p" 2>/dev/null ||break;sleep .2;done
 kill -TERM "$p" 2>/dev/null ||:;wait "$p" 2>/dev/null||:
 exit "$code"
}
trap down EXIT
for _ in $(seq 1 18);do
 kill -0 "$p"
 timeout -k 1s 3s gz topic -l > "$HOME/topics" 2>&1||:
 if grep -Fqx /gazebo/xgc_empty/world_stats "$HOME/topics";then break;fi
 sleep .3
done
grep -Fqx /gazebo/xgc_empty/world_stats "$HOME/topics"
rc=0;timeout -s INT -k 1s 6s stdbuf -oL -eL gz topic -e /gazebo/xgc_empty/world_stats >"$HOME/stats" 2>&1||rc=$?
test "$rc" = 124 ||test "$rc" = 0
python3 -B - "$HOME/stats" <<'PY'
import sys,re
s=open(sys.argv[1]).read()
n=list(map(int,re.findall(r'iterations:\s*(\d+)',s)))
assert len(n)>=2 and n[-1]>n[0] and 'sim_time' in s and 'paused: false' in s
print('PASS headless Gazebo world and advancing simulation',n[0],n[-1])
PY
kill -0 "$p"
WORLD
test -z "$(command -v gz ||:)"
echo 'PASS Classic isolated to Noetic shell'

# Verify the public headers after the clean runtime tests. The separate
# compiler cache comes from the same empty Noble image and signed indexes.
test "$(dpkg-query -W -f='${db:Status-Status}' libfmt-dev)" = installed
test ! -e /opt/ros/noetic/include/fmt
test -s /opt/ros/noetic/lib/librosfmt9.so
mkdir -p /var/cache/apt/archives/sdk/partial
apt-get -o Dir::Cache::archives=/var/cache/apt/archives/sdk install \
  --no-install-recommends --no-remove -y g++ libboost-dev liblog4cxx-dev
test -z "$(dpkg --audit)"
apt-get check
timeout -k 5s 90s bash -eo pipefail -s <<'CLIENT'
source /opt/ros/noetic/setup.bash
set -u
test "$(rosversion -d)" = noetic
readelf -d /opt/ros/noetic/lib/librosfmt9.so > /tmp/rosfmt.dynamic
grep -Fq 'Shared library: [libfmt.so.9]' /tmp/rosfmt.dynamic
cat > /tmp/format-client.cpp <<'CPP'
#include <rosfmt/full.h>
#include <string>

int main() {
  const std::string name = "Noetic";
  if (rosfmt::format("{} {}", name, 9) != "Noetic 9") return 1;
  return fmt::format("{}", 42) == "42" ? 0 : 2;
}
CPP
g++ -std=c++17 -I/opt/ros/noetic/include /tmp/format-client.cpp \
    -L/opt/ros/noetic/lib -lrosfmt9 -lfmt -o /tmp/format-client
/tmp/format-client
echo 'PASS installed rosfmt SDK and system fmt 9'
CLIENT
