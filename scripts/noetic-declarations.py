#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Verify the original ROS BSD declarations and matching distribution notices."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
INDEX = "915997c778f704825c7d41547360a0413c474d4ce33e78dbbe72328c7e088198"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def ordered(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, 'Duplicate JSON field')
        obj[key] = value
    return obj


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path, expected=None):
    require(path.resolve() == path and path.is_file(), 'Expected a regular file')
    data = path.read_bytes()
    require(expected is None or digest(data) == expected, 'Notice checksum mismatch')
    return data


def verify(ros, evidence, lock):
    index = json.loads(read(evidence / 'index.json', INDEX), object_pairs_hook=ordered)
    manifest = json.loads(read(ros / 'manifest.json', index['rosManifestSHA256']), object_pairs_hook=ordered)
    revisions = json.loads(read(lock), object_pairs_hook=ordered)['revisions']
    require(revisions == {k: v['commit'] for k, v in manifest['sources'].items()}, 'Source lock changed')
    read(ros / 'NOTICE', manifest['noticeSHA256'])
    required = set(index['originalFiles']) | {'index.json'}
    for path in evidence.rglob('*'):
        require(not path.is_symlink(), 'Linked notice entry')
        if not path.is_dir():
            name = path.relative_to(evidence).as_posix()
            require(name in required, 'Unexpected notice file')
            required.remove(name)
    require(not required, 'Missing notice file')
    for name, sha in index['originalFiles'].items():
        read(evidence / name, sha)
    packages = {item['name']: (name, item)
                for name in manifest['declarationOnly']
                for item in manifest['sources'][name]['packages']}
    require(packages.keys() == index['packages'].keys(), 'Manifest inventory changed')
    for package, row in index['packages'].items():
        source, entry = packages[package]
        require(source == row['source'] and revisions[source] == row['commit'], 'Unexpected source')
        require(entry['sha256'] == row['manifestSHA256'], 'Manifest hash changed')
        xml = ET.fromstring(read(ros / row['manifest'], entry['sha256']))
        require(xml.findtext('name') == package and xml.findtext('version') == row['version'],
                'Manifest identity changed')
        require([tag.text for tag in xml.findall('license')] == entry['licenses'] == ['BSD'],
                'Original license declaration changed')
    require(set(manifest['declarationOnly']) == set(index['sourceMatches']),
            'Every declaration requires a corresponding source match')
    require(all(row['additionalEvidence'] != 'manifest-declaration' for row in index['packages'].values()),
            'Declarations alone are not sufficient')
    return {'packages': len(packages), 'sources': len(manifest['declarationOnly']),
            'matchingDebianSources': len(index['sourceMatches']),
            'declarationOnlyPackages': sorted(k for k, row in index['packages'].items()
                                             if row['additionalEvidence'] == 'manifest-declaration'),
            'indexSHA256': INDEX}


def install(ros, evidence, lock, dest):
    result = verify(ros, evidence, lock)
    if dest:
        require(dest.parent.resolve() == dest.parent and dest.parent.is_dir()
                and not dest.exists() and not dest.is_symlink(), 'Use a new destination')
        require(not any(dest.is_relative_to(source) for source in (ros, evidence)),
                'Destination must be separate from the original inputs')
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix='.bsd-notices-') as tmp:
            stage = Path(tmp) / 'contents'
            shutil.copytree(evidence, stage, symlinks=True)
            require(verify(ros, stage, lock) == result, 'Staged evidence differs')
            require(not dest.exists() and not dest.is_symlink(), 'Destination exists')
            stage.rename(dest)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ros', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, default=ROOT / 'declarations')
    parser.add_argument('--lock', type=Path, default=ROOT / '.xgc2/build-inputs.json')
    parser.add_argument('--dest', type=Path)
    args = parser.parse_args()
    result = install(args.ros.absolute(), args.evidence.absolute(), args.lock.absolute(),
                     args.dest.absolute() if args.dest else None)
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, ET.ParseError, RuntimeError) as exc:
        raise SystemExit('Declaration verification failed. ' + str(exc))
