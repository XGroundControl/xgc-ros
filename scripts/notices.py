#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Attach original notices, checked source pins and build evidence to a new package root."""
from pathlib import Path
import argparse,hashlib,json,shutil,sys

BASE=Path(__file__).resolve().parents[1]


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def sha(path):
    check(path.is_file() and not path.is_symlink(), 'Expected a regular file')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(path):
    check(path.resolve()==path and path.is_dir(),'Expected a new normalized source path')
    rows={}
    for p in sorted(path.rglob('*')):
        check(not p.is_symlink(),'Linked notices are not accepted')
        if p.is_file():
            rows[p.relative_to(path).as_posix()]=sha(p)
        else:
            check(p.is_dir(),'Unsupported notice entry')
    check(bool(rows),'No notices')
    return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def verify(ros,gazebo):
    expected=json.loads((BASE/'.xgc2/notices.json').read_bytes())
    check(inventory(ros)==expected['ros'] and inventory(gazebo)==expected['gazebo'],'Notice inventory mismatch')
    doc=json.loads((ros/'manifest.json').read_bytes())
    source=json.loads((BASE/'.xgc2/build-inputs.json').read_bytes())
    check(sha(ros/'NOTICE')==doc['noticeSHA256'],'Notice changed')
    check(len(doc['sources'])==102 and source['revisions']=={k:d['commit'] for k,d in doc['sources'].items()},
          'ROS commit inventory mismatch')
    gaz=json.loads((gazebo/'sources.json').read_bytes())
    check(gaz['lock_sha256']==sha(BASE/'gazebo/sources.lock.json') and len(gaz['components'])==9,
          'Gazebo input mismatch')
    check(sha(gazebo/'assets.json')==gaz['assets_sha256'],'Asset inventory changed')
    check(doc['declarationOnly']==expected['declarationOnly'],'Missing declaration review')
    return doc


def install(ros,gazebo,dest):
    doc=verify(ros,gazebo)
    check(dest.resolve()==dest and dest.is_dir() and not list(dest.iterdir()), 'Expected empty package documentation')
    shutil.copytree(ros,dest/'ros')
    shutil.copytree(gazebo,dest/'gazebo')
    shutil.copyfile(BASE/'LICENSE',dest/'LICENSE')
    shutil.copyfile(BASE/'NOTICE',dest/'NOTICE')
    for key in ('builder','build-inputs','notices'):
        shutil.copyfile(BASE/'.xgc2'/(key+'.json'),dest/(key+'.json'))
    for key in ('LICENSE','NOTICE','sources.lock.json'):
        shutil.copyfile(BASE/'gazebo'/key,dest/('gazebo-'+key))
    with (dest/'copyright').open('xb') as stream:
        for path in (BASE/'NOTICE', BASE/'LICENSE', BASE/'gazebo/NOTICE', ros/'NOTICE', gazebo/'copyright'):
            stream.write(path.read_bytes()+b'\n\n')
    print('Packaged notices for 102 ROS sources and 9 Gazebo sources')
    if doc['declarationOnly']:
        print('See notices.json for sources with declarations only.',file=sys.stderr)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--ros',type=Path,required=True)
    parser.add_argument('--gazebo',type=Path,required=True)
    parser.add_argument('--dest',type=Path)
    parser.add_argument('--require-full-text',action='store_true')
    args=parser.parse_args()
    data=verify(args.ros,args.gazebo)
    if args.require_full_text:
        check(not data['declarationOnly'],'Review required for declaration-only sources')
    if args.dest:
        install(args.ros,args.gazebo,args.dest)
