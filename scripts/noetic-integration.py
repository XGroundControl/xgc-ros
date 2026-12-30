#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Apply and verify an exact Noetic integration in a disposable source tree."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PY = "lib/python3/dist-packages"
URDF = "9c8ab87a9c7457bd9e9851ff86c78ada161c9e7e"
MARKERS = {
    "media_export": "Registration key for packages exporting OGRE resource paths.",
    "rosbag_migration_rule": "Registration key for packages providing message migration rules.",
}
QT = {
    "rqt_pose_view": ("gl_dependency", "python3-qt5-bindings-gl"),
    "rqt_web": ("webkit_dependency", "python3-qt5-bindings-webkit"),
    # The old Qt 4 marker installed no run dependency. Retain the existing
    # matplotlib and numpy requirements, keeping the Qwt backend optional.
    "rqt_plot": ("qwt_dependency", None),
}


def require(ok, text):
    if not ok:
        raise ValueError(text)


def read(path):
    require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
            f"Expected single regular file {path.name}")
    return path.read_bytes()


def original(src, revisions, name):
    package, rel = name.split("/", 1)
    ref = revisions[package]
    require((src / package).resolve() == src / package, "Linked source directory")
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-C", src / package, "-c", "protocol.allow=never",
         "cat-file", "blob", ref + ":" + rel],
        env={"PATH": "/usr/bin:/bin", "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1",
             "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"})


def replace(text, before, after):
    require(text.count(before) == 1, "Unrecognized upstream implementation")
    return text.replace(before, after)


def cmake(name):
    return f"""cmake_minimum_required(VERSION 3.10)
project({name})
find_package(catkin REQUIRED)
catkin_package()
"""


def system_rosfmt(text):
    """Keep rosfmt9 and its catkin interface. Use the matching distro fmt SDK."""
    require(hashlib.sha256(text.encode()).hexdigest() ==
            "1cc36d499e334108d24b487d267adbdc0fd6f0e99c9666aec4c6cb7571d932d1",
            "Review the updated rosfmt build rules")
    start = text.index("# Get fmt from an official release")
    end = text.index("if(CATKIN_ENABLE_TESTING)")
    install = text.index("install(\n\tDIRECTORY include/rosfmt/")
    return text[:start] + """find_package(fmt 9.1.0 EXACT CONFIG REQUIRED)
catkin_package(
    INCLUDE_DIRS include
    CATKIN_DEPENDS roscpp rosconsole
    LIBRARIES rosfmt9 fmt
)
add_library(rosfmt9 src/rosfmt.cpp)
target_include_directories(rosfmt9 PUBLIC include ${catkin_INCLUDE_DIRS})
target_link_libraries(rosfmt9 fmt::fmt ${catkin_LIBRARIES})

""" + text[end:text.index("install(", end)] + text[install:]


def changes(src, revisions):
    """Map file to (prior bytes or None, staged bytes, expected installation)."""
    require(revisions.get("urdfdom_py") == URDF, "Unexpected parser revision")
    require(not (set(MARKERS) | {row[0] for row in QT.values()}) & revisions.keys(),
            "Placeholder source reintroduced")
    result = {}
    def edit(path, installed, transform):
        prior = original(src, revisions, path)
        result[path] = (prior, transform(prior.decode()).encode(), installed)
    def new(path, contents, installed=None):
        result[path] = (None, contents.encode(), installed)

    require(revisions.get("rosfmt") == "d39d897b47ed8c071f29186a529f55a83c9720ff",
            "Unexpected rosfmt revision")
    edit("rosfmt/CMakeLists.txt", None, system_rosfmt)

    for name, description in MARKERS.items():
        new(f"{name}/CMakeLists.txt", cmake(name))
        new(f"{name}/package.xml", f"""<?xml version="1.0"?>
<package format="2">
  <name>{name}</name>
  <version>1.0.0</version>
  <description>{description}</description>
  <maintainer email="apt@xgroundcontrol.com">XGroundControl Maintainers</maintainer>
  <license>LicenseRef-XGC-NonCommercial-1.0</license>
  <buildtool_depend>catkin</buildtool_depend>
</package>
""", f"share/{name}/package.xml")

    def dependency(name):
        return f"  <exec_depend>{name}</exec_depend>\n"
    for name, (old, target) in QT.items():
        after = dependency(target) if target else ""
        edit(f"{name}/package.xml", f"share/{name}/package.xml",
             lambda xml: replace(xml, dependency(old), after))

    def without_logo(start, end, body):
        def apply(text):
            require(text.count(start) == 1, "Unexpected desktop client")
            a = text.index(start)
            b = text.index(end, a)
            return text[:a] + body + text[b:]
        return apply
    edit("qt_gui_core/qt_gui/src/qt_gui/about_handler.py", PY + "/qt_gui/about_handler.py",
         without_logo("        logo = ", "        text +=", "        text = ''\n"))
    edit("rqt/rqt_gui/src/rqt_gui/main.py", PY + "/rqt_gui/main.py",
         without_logo("        from python_qt_binding.QtGui import QIcon", "        return app",
                      "        app = super(Main, self).create_application(argv)\n"))

    license_data = original(src, revisions, "urdfdom_py/LICENSE")
    require(hashlib.sha256(license_data).hexdigest() ==
            "3011abf9c3759e2fbf3bb3e5fba89997d2ed8a01ed3f7d4d37e8510cf9fbf39d",
            "Review the upstream parser license file")
    def package(xml):
        xml = replace(xml, dependency("rclpy"), '  <buildtool_depend>catkin</buildtool_depend>\n' +
                      dependency("rospy"))
        return replace(xml, '<build_type>ament_python</build_type>', '<build_type>catkin</build_type>')
    edit("urdfdom_py/package.xml", "share/urdfdom_py/package.xml", package)
    new("urdfdom_py/CMakeLists.txt", cmake("urdfdom_py") + """
install(DIRECTORY src/urdf_parser_py DESTINATION ${CATKIN_GLOBAL_PYTHON_DESTINATION}
        FILES_MATCHING PATTERN "*.py")
install(PROGRAMS display_urdf DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION})
install(FILES LICENSE DESTINATION ${CATKIN_PACKAGE_SHARE_DESTINATION})
""")
    edit("urdfdom_py/src/urdf_parser_py/urdf.py", PY + "/urdf_parser_py/urdf.py",
         lambda text: replace(text, "class Robot(xmlr.Object):\n", """class Robot(xmlr.Object):
    @classmethod
    def from_parameter_server(cls, key="robot_description"):
        import rospy
        return cls.from_xml_string(rospy.get_param(key))

"""))
    edit("urdfdom_py/src/urdf_parser_py/display_urdf.py", PY + "/urdf_parser_py/display_urdf.py",
         lambda text: replace(replace(text, "type=argparse.FileType('r'),",
                                      "type=argparse.FileType('r'), nargs='?',"),
                              "robot = URDF.from_xml_string(args.file.read())",
                              "robot = URDF.from_parameter_server() if args.file is None else URDF.from_xml_string(args.file.read())"))
    new("urdfdom_py/display_urdf", """#!/usr/bin/python3
from urdf_parser_py.display_urdf import main

if __name__ == "__main__":
    main()
""", "lib/urdfdom_py/display_urdf")
    return result


def integrate(src, prefix=None):
    revisions = json.loads(read(ROOT / ".xgc2/build-inputs.json"))["revisions"]
    edits = changes(src, revisions)
    for name in MARKERS:
        folder = src / name
        if prefix is None:
            require(not folder.exists() and not folder.is_symlink(), "Expected a new marker package")
        else:
            require(set(p.name for p in folder.iterdir()) == {"CMakeLists.txt", "package.xml"},
                    "Unexpected files in marker package")
    for path, (old, staged, installed) in edits.items():
        file = src / path
        expected = staged if prefix else old
        if expected is None:
            require(not file.exists() and not file.is_symlink() and file.resolve() == file,
                    "Refusing to overwrite an existing file")
        else:
            require(read(file) == expected, "Integration input drift in " + path)
        if prefix and installed:
            require(read(prefix / installed) == staged, "Unexpected installed file " + installed)
    if prefix:
        require(read(prefix / "share/urdfdom_py/LICENSE") == original(src, revisions, "urdfdom_py/LICENSE"),
                "Installed parser notice changed")
    for path, (old, staged, _) in edits.items():
        file = src / path
        if prefix and old is None:
            file.unlink()
        else:
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(old if prefix else staged)
    if prefix:
        for name in MARKERS:
            (src / name).rmdir()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=ROOT / "src")
    parser.add_argument("--restore-after-install", type=Path)
    args = parser.parse_args()
    integrate(args.src.absolute(), args.restore_after_install)
