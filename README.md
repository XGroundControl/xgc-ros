# ROS 1 Noetic for Ubuntu 24.04

Build one native Debian package for amd64 or arm64. It installs a selected
Noetic environment at `/opt/ros/noetic` and Gazebo Classic 11.15.1 under
`/opt/ros/noetic/opt/gazebo`. Both share the same shell setup.

## Build and test

Use a clean Ubuntu 24.04 host with Bash, Docker Engine, Buildx, Git, dpkg
and Python 3.12. Build on the target architecture. The Gazebo submodule
must be present at the commit recorded by this tree.

```sh
git clone --recurse-submodules --branch main https://github.com/XGroundControl/xgc-ros.git
cd xgc-ros
python3 -IB tests/contracts.py
./bootstrap.sh package
```

For an isolated component check, run `.xgc2/scripts/build.sh --local ros`
or `.xgc2/scripts/build.sh --local gazebo`. Each command tests and cleans
its own prefix. Only the full build produces a Debian package.

CI uses four independent native jobs. Each architecture builds ROS and
Gazebo with up to four workers per job. Each component stages its licensed
runtime subset and notices before upload. These compressed intermediate
files expire after one day. Assembly accepts only the matching pair from
successful jobs in the same workflow run, checked against producer digests,
source revisions, build recipe, target architecture and job attempt.
Retry failed jobs within the retention window. Start a new build if the
inputs change or the parts expire. Final packages and manifests are kept
for 14 days.

The build checks the base image index and architecture, builds a toolchain
from the locked recipe and fetches 102 ROS repositories and nine Gazebo
archives. Compilation runs without network access. A separate container
downloads system dependencies before an offline cold install. Tests exercise
URDF parsing, a ROS master, publish and subscribe, two rosbag compression
modes and a headless world with advancing simulation time. The package in
`debs/` is local build output. Ubuntu dependency updates can change it.

## Use

Inspect the package and install it on a clean Noble system. Installing it
replaces the older `xgc2-ros-noetic` package. Check the component list before
changing an existing environment.

```sh
deb="debs/xgc-ros-noetic_1.0.1-3~noble_$(dpkg --print-architecture).deb"
dpkg-deb --info "$deb"
sudo apt install "./$deb"
source /opt/ros/noetic/setup.bash
rosversion -d
rospack find mavros
gzserver --version
```

Keep Jazzy and Noetic in separate shells. Before using MAVROS, follow the
[GeographicLib instructions](geodata.md) for separately obtained model data.

## Component scope

[packages.txt](packages.txt) lists the 247 catkin inputs. VRPN is built
separately. The profile includes RViz, perception libraries, MAVROS, the
VRPN client, controller manager and joint state controller. It excludes
`control_msgs`, `four_wheel_steering_msgs`, `control_toolbox`, their dependent
controllers, the joint trajectory RQt plugin and MAVROS SITL tests.
The [selection check](scripts/select-noetic.py) enforces the full list.
Applications that need those packages require another environment.

Gazebo includes an empty world, the sun, ground plane and headless rendering
resources. Its GUI assets and example worlds, gazebo_ros, tutorials, the
Python 2 mavftpfuse helper and two desktop logos are omitted. System DejaVu
fonts replace upstream proprietary fonts. The separate mavftp command stays
available.

## Source and notices

The [integration license](LICENSE) applies to original integration work.
Upstream components keep their own terms. The [source lock](.xgc2/build-inputs.json),
[notices](NOTICE), [distribution records](declarations/NOTICE),
[media credits](media/MEDIA_NOTICE), [Lisp terms](scripts/roslisp/NOTICE) and
[Gazebo notices](gazebo/NOTICE) identify their respective inputs. The package
includes a consolidated copyright file in `/usr/share/doc/xgc-ros-noetic/`.
