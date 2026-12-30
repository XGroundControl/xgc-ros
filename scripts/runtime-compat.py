#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Adapt two Python modules and omit one Python 2 utility in a disposable Noetic package staging prefix."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

# Only the integration tool uses the first-party license. Both edited files
# retain the original Willow Garage BSD notices and source license.
RULES = {
    'joint_state_publisher': (
        'ccb4446b9092e7f6d7956d7058d17745df7f8475',
        'b5254705140240f4327e926096096815704bc69588b35eaea6d53013602ccd1f',
        'deb120ffc75a2f39ac11f54ff39f39a983db5ff6f15d8fdd60cfd106961ba284',
        ((b'self.free_joints.iteritems()', b'self.free_joints.items()'),)),
    'rosmsg': (
        'f8560543dbc456c3f1b39d7c016011985c207490',
        'd85c2b87add42bc65df3f5acc08ab5d7c1650b6dc06c2b2394eb0835101b3816',
        '907ec2219162238ac351f4adf2c201eb96a7c60bee3112b94b03b73e10b4e4d1',
        ((b'import collections\n', b'import collections\nimport collections.abc\n'),
         (b'collections.Hashable', b'collections.abc.Hashable'))),
}


def require(value, reason):
    if not value:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def regular(file):
    require(file.resolve() == file and file.is_file() and file.stat().st_nlink == 1,
            'Expected an unlinked, single-owner staging file')


def caches(source):
    yield source.with_suffix('.pyc')
    folder = source.parent / '__pycache__'
    if folder.is_symlink() or folder.exists():
        require(folder.is_dir() and folder.resolve() == folder, 'Unexpected Python cache directory')
        for suffix in ('', '.opt-1', '.opt-2'):
            yield folder / ('__init__.cpython-312' + suffix + '.pyc')


def run(prefix, check_only):
    require(prefix.is_absolute() and prefix.is_dir() and prefix.resolve() == prefix,
            'Use a normalized absolute prefix')
    require(check_only or prefix != Path('/opt/ros/noetic'), 'Refusing to edit the installed prefix')
    root = Path(__file__).resolve().parents[1]
    pins = json.loads((root / '.xgc2/build-inputs.json').read_bytes())['revisions']
    require(pins['joint_state_publisher'] == RULES['joint_state_publisher'][0]
            and pins['ros_comm'] == RULES['rosmsg'][0]
            and pins['mavros'] == '08142be72799b2685f89fde317756c1a9507e327',
            'Runtime source revision changed')
    tool = prefix / 'lib/mavros_extras/mavftpfuse'
    if check_only:
        require(not tool.exists() and not tool.is_symlink(), 'Python 2 FUSE tool is unsupported')
    else:
        regular(tool)
        require(sha(tool.read_bytes()) == '256a64705d9cf403ff0f4c6cb2d11017e18b1919e00efe6d62400979de2092e6',
                'Unexpected MAVROS FUSE tool')
    changes = {}
    stale = []
    for name, (_, before, after, edits) in RULES.items():
        path = prefix / 'lib/python3/dist-packages' / name / '__init__.py'
        regular(path)
        data = path.read_bytes()
        require(sha(data) == (after if check_only else before), name + ' source hash mismatch')
        if check_only:
            continue
        original = data
        for old, new in edits:
            require(data.count(old) == 1, name + ' edit does not match exactly once')
            data = data.replace(old, new, 1)
        require(sha(data) == after and data.splitlines()[:30] == original.splitlines()[:30],
                name + ' output or copyright header changed')
        compile(data, name + '/__init__.py', 'exec')
        changes[path] = data
        for cache in caches(path):
            if cache.is_symlink() or cache.exists():
                regular(cache)
                stale.append(cache)

    # Validate both sources and all cache paths before touching the staged copy.
    if not check_only:
        tool.unlink()
        for cache in stale:
            cache.unlink()
        for path, data in changes.items():
            path.write_bytes(data)
            require(path.read_bytes() == data, 'Could not verify the staged result')
    return {name: {'revision': row[0], 'sha256': row[2]} for name, row in RULES.items()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', type=Path, required=True)
    parser.add_argument('--check', action='store_true', help='verify the adapted files without writing')
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.prefix, args.check), sort_keys=True))
    except (OSError, ValueError, RuntimeError, SyntaxError) as exc:
        raise SystemExit('Runtime compatibility check failed. ' + str(exc))
