#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Exercise the two installed Python paths without starting a ROS node."""
from pathlib import Path

import joint_state_publisher
import rosmsg
import yaml


def check(ok):
    if not ok:
        raise RuntimeError('Noetic Python runtime regression')


for module in (joint_state_publisher, rosmsg):
    path = Path('/opt/ros/noetic/lib/python3/dist-packages') / module.__name__ / '__init__.py'
    check(Path(module.__file__).resolve() == path)

publisher = joint_state_publisher.JointStatePublisher.__new__(joint_state_publisher.JointStatePublisher)
bounded = {'min': -1.0, 'max': 1.0, 'position': 0.875}
continuous = dict(bounded, continuous=True)
publisher.free_joints = {'bounded': bounded, 'continuous': continuous}
publisher.update(0.25)
check(bounded['position'] == 1.0 and bounded['forward'] is False)
check(continuous['position'] == -1.0)
publisher.update(0.25)
check(bounded['position'] == 0.75 and continuous['position'] == -0.75)
print('PASS joint_state_publisher positive delta, reversal and wraparound')

check(rosmsg.rosmsg_cmd_prototype(['msg', 'std_msgs/Int16', '-H']) == 'data: 0')
rosmsg.init_rosmsg_proto()
obj = yaml.safe_load('z: 4\na: {b: 3}')
check(list(obj) == ['z', 'a'] and obj['a']['b'] == 3)
try:
    yaml.safe_load('? [a, b]\n: 1')
except yaml.constructor.ConstructorError:
    pass
else:
    raise RuntimeError('Expected rejection of an unhashable YAML key')
print('PASS rosmsg prototype and subsequent YAML mapping')
