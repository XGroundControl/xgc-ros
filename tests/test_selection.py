#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Check the selected Noetic profile, locked dependencies and media boundaries."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
scope = runpy.run_path(str(ROOT / 'scripts/select-noetic.py'))
source = scope['SOURCES']


class Profile(unittest.TestCase):
    def test_inventory(self):
        rows = source['load'](ROOT)
        self.assertEqual(len(rows), 102)
        self.assertEqual(set(rows).intersection(scope['ABSENT']), {'ros_controllers'})
        self.assertEqual(len(scope['components']()), 247)
        self.assertEqual(len(scope['ABSENT']), 13)
        self.assertFalse(scope['components']() & scope['ABSENT'])
        self.assertTrue({'controller_manager', 'joint_state_controller', 'rviz',
                         'mavros', 'media_export'} <= scope['components']())

    def test_mixed_repositories(self):
        for repo, names in scope['EXCLUDED'].items():
            for name in names:
                self.assertFalse(source['selected'](repo, name + '/package.xml'))
            self.assertTrue(source['selected'](repo, 'LICENSE'))
        self.assertTrue(source['selected']('mavros', 'mavros/package.xml'))
        self.assertTrue(source['selected']('ros_controllers', 'imu_sensor_controller/package.xml'))

    def test_declarations(self):
        lock = json.loads((ROOT / '.xgc2/notices.json').read_bytes())
        data = json.loads((ROOT / 'declarations/index.json').read_bytes())
        self.assertEqual(set(data['sourceMatches']), set(lock['declarationOnly']))
        self.assertEqual(len(data['sourceMatches']), 5)
        self.assertEqual(len(data['packages']), 7)
        for path, digest in data['originalFiles'].items():
            self.assertEqual(source['sha']((ROOT / 'declarations' / path).read_bytes()), digest)

    def test_rosfmt_uses_system_sdk(self):
        adapt = runpy.run_path(str(ROOT / 'scripts/noetic-integration.py'))['system_rosfmt']
        with self.assertRaises(ValueError):
            adapt('project(rosfmt)')
        self.assertIn('libfmt-dev', (ROOT / 'apt-host.txt').read_text().splitlines())
        self.assertIn('"libfmt-dev"', (ROOT / 'scripts/package-deb.sh').read_text())
        if (ROOT / 'src').is_dir():
            original = (ROOT / 'src/rosfmt/CMakeLists.txt').read_text()
            adapted = adapt(original)
            self.assertIn('find_package(fmt 9.1.0 EXACT CONFIG REQUIRED)', adapted)
            self.assertIn('LIBRARIES rosfmt9 fmt', adapted)
            self.assertNotIn('ExternalProject', adapted)
            self.assertNotIn('https:', adapted)
            with self.assertRaises(ValueError):
                adapt(original + '\n')

    def test_closed_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp).resolve()
            for name in ('mavros', 'vrpn_client_ros', 'joint_state_controller', 'controller_manager',
                         'rospy', 'rosbag', 'rviz', 'urdfdom_py', 'media_export', 'rosbag_migration_rule'):
                manifest = prefix / 'share' / name / 'package.xml'
                manifest.parent.mkdir(parents=True)
                manifest.touch()
            scope['installed'](prefix)
            for name in scope['ABSENT']:
                path = prefix / 'share' / name
                path.symlink_to('does-not-exist')
                with self.assertRaises(ValueError):
                    scope['installed'](prefix)
                path.unlink()
            (prefix / 'lib').mkdir()
            (prefix / 'lib/libmavros_sitl_test.so').touch()
            with self.assertRaises(ValueError):
                scope['installed'](prefix)
