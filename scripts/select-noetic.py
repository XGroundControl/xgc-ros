#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Narrow the checked out source tree before running catkin."""
import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
from xml.etree.ElementTree import parse

ROOT = Path(__file__).resolve().parents[1]
SOURCES = runpy.run_path(str(Path(__file__).resolve().with_name('noetic-sources.py')))
EXCLUDED = SOURCES['EXCLUDED']
ABSENT = {'control_msgs', 'four_wheel_steering_msgs', 'control_toolbox'}
ABSENT.update(name for names in EXCLUDED.values() for name in names)
COUNT = 247


def require(value, message):
    if not value:
        raise ValueError(message)


def remove(src):
    require(src.resolve() == src, 'Expected an isolated source directory')
    revisions = SOURCES['load'](ROOT)
    require(not ABSENT.intersection(revisions.keys() - EXCLUDED.keys()), 'Excluded source')
    SOURCES['verify'](src, revisions)
    clean = []
    for repo, names in EXCLUDED.items():
        for name in names:
            folder = src / repo / name
            require(folder.resolve() == folder and folder.is_dir() and
                    parse(folder / 'package.xml').findtext('name') == name,
                    'Unexpected component layout')
            clean.append(folder)
    for folder in clean:
        shutil.rmtree(folder)


def components():
    rows = (ROOT / 'packages.txt').read_text().splitlines()
    result = [line for line in rows if line and not line.startswith('#')]
    require(len(result) == COUNT and result == sorted(set(result)), 'Invalid package inventory')
    require(not ABSENT.intersection(result), 'Excluded package')
    return set(result)


def inspect(src):
    from catkin_pkg.packages import find_packages
    from catkin_pkg.topological_order import topological_order_packages
    packages = find_packages(str(src), exclude_subspaces=True, warnings=[])
    ids = {pkg.name for pkg in packages.values()}
    require(len(packages) == COUNT and ids == components(), 'Unexpected set of catkin packages')
    for pkg in packages.values():
        for tag in ('build_depends', 'build_export_depends', 'buildtool_depends',
                    'buildtool_export_depends', 'exec_depends'):
            for dep in getattr(pkg, tag):
                require(dep.name not in ABSENT, pkg.name + ' requires excluded ' + dep.name)
    order = topological_order_packages(packages)
    require(len(order) == len(packages) and all(path for path, pkg in order),
            'Invalid dependency order')
    print('PASS', len(order), 'packages in topological order')


def installed(prefix):
    require(prefix.resolve() == prefix and prefix.is_dir(), 'Missing install prefix')
    for name in ABSENT:
        for sub in ('share', 'include', 'lib', 'lib/python3/dist-packages',
                    'share/gennodejs/ros', 'share/common-lisp/ros', 'share/roseus/ros'):
            require(not os.path.lexists(prefix / sub / name), 'Excluded installed package ' + name)
        for path in ('lib/lib' + name + '.so', 'lib/pkgconfig/' + name + '.pc'):
            require(not os.path.lexists(prefix / path), 'Excluded library ' + name)
    require(not os.path.lexists(prefix / 'lib/libmavros_sitl_test.so'), 'Unexpected SITL test')
    for name in ('mavros', 'vrpn_client_ros', 'joint_state_controller', 'controller_manager',
                 'rospy', 'rosbag', 'rviz', 'urdfdom_py', 'media_export', 'rosbag_migration_rule'):
        require((prefix / 'share' / name / 'package.xml').is_file(), 'Missing ' + name)
    print('Verified installed ROS profile')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('select', 'check', 'installed'))
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    {'select': remove, 'check': inspect, 'installed': installed}[args.action](args.directory.absolute())
