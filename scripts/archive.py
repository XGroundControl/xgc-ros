#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Verify and copy the expanded source bundle for an offline checkout step."""
from pathlib import Path
import argparse,hashlib,json,stat,shutil,re
BASE=Path(__file__).resolve().parents[1]


def check(ok):
    if not ok:
        raise ValueError('Invalid expanded source inventory')


def validated():
    record=BASE/'SOURCES.json'
    check(not record.is_symlink() and record.is_file())
    doc=json.loads(record.read_bytes())
    check(set(doc)=={'schema','source','gazebo','files'} and doc['schema']==1)
    check(re.fullmatch('[0-9a-f]{40}',doc['source']))
    check(json.loads((BASE/'.xgc2/builder.json').read_bytes())['gazebo']==doc['gazebo'])
    files=doc['files']
    for name,row in files.items():
        f=BASE/name
        check(f.is_file() and f.resolve()==f and f.is_relative_to(BASE) and str(f.relative_to(BASE))==name)
        check(hashlib.sha256(f.read_bytes()).hexdigest()==row['sha256'])
        check(bool(f.stat().st_mode&0o111)==row['executable'])
    check({'bootstrap.sh','gazebo/bootstrap.sh','scripts/recipe.py','.xgc2/builder.json'}<=set(files))
    return files


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['check','copy'])
    p.add_argument('target',nargs='?',type=Path)
    args=p.parse_args()
    entries=validated()
    if args.mode=='copy':
        dest=args.target
        check(dest and dest.resolve()==dest and dest.is_dir() and not list(dest.iterdir()))
        for name in entries:
            (dest/name).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy(BASE/name,dest/name)
