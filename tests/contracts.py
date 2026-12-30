#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Offline checks for the locked Noble recipe, source inputs and packaging rules."""
import copy
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import recipe as r


def refused(fn,*args):
    try:
        fn(*args)
    except (ValueError,KeyError,TypeError):
        return
    raise AssertionError('Unapproved input')


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    lock=r.checked(ROOT)
    assert (ROOT/'DISTRO').read_text().strip()=='noetic'
    assert (ROOT/'gazebo/VERSION').read_text().strip()=='11.15.1'
    source=json.loads((ROOT/'.xgc2/build-inputs.json').read_bytes())
    assert len(source['revisions'])==102
    for field,name in [('gazebo','gazebo/sources.txt'),('spec','upstream.repos')]:
        assert r.digest((ROOT/name).read_bytes())=='sha256:'+source[field]
    assert len(json.loads((ROOT/'gazebo/sources.lock.json').read_bytes())['components'])==9
    for p in (ROOT/'LICENSE',ROOT/'gazebo/LICENSE'):
        assert r.digest(p.read_bytes())=='sha256:8ef0acc5959c711a21a16006d3d2d4a5bd6a99ef738a511087cbb67c9fef90e2'
    for file in (ROOT/'.xgc2/scripts/build.sh',ROOT/'bootstrap.sh',ROOT/'scripts/check-base.sh',
                 ROOT/'scripts/package-deb.sh',ROOT/'gazebo/bootstrap.sh',*(ROOT/'.github/scripts').glob('*.sh')):
        subprocess.run(['bash','-n',file],check=True)
    for path in [ROOT/'scripts',ROOT/'tests',ROOT/'.xgc2/scripts']:
        for file in path.glob('*.py'):
            compile(file.read_bytes(),str(file),'exec')
    for name,row in source['revisions'].items():
        assert re.fullmatch('[0-9a-f]{40}', row) and row!='0'*40
    assert 'XGroundControl/xgc-gazebo.git' in (ROOT/'.gitmodules').read_text()
    packager=(ROOT/'scripts/package-deb.sh').read_text()
    assert 'XGroundControl Maintainers <apt@xgroundcontrol.com>' in packager
    assert packager.count('noetic-assets.py" verify')==1 and packager.count('cp -R "$ROOT/ros-assets"')==1
    assert packager.count('LLGPL_NOTICE')==1 and packager.count('rm -rf -- "$pkg/opt/ros/noetic/share/roslisp/')==1
    assert packager.count('stage_runtime.py')==1 and packager.count('geodata.py')==1
    assert all(packager.count(name)==1 for name in
               ('noetic-declarations.py', 'noetic-media.py', '["omit_examples"]'))
    assert "python3-psutil" in packager
    assert packager.count('scripts/runtime-compat.py') == 3
    assert 'runtime-compat.py" --prefix "$prefix" --check' in packager
    assert '    - python3-psutil' in (ROOT/'.xgc2/product.yml').read_text().splitlines()
    assert 'scripts/noetic-integration.py' in (ROOT/'bootstrap.sh').read_text()
    smoke = ROOT/'.github/scripts/check-python.py'
    compile(smoke.read_bytes(),str(smoke),'exec')
    assert 'python3 -B /test/check-python.py' in (ROOT/'.github/scripts/check-install.sh').read_text()
    assert 'sbcl' in (ROOT/'apt-host.txt').read_text().splitlines()
    assert '    - sbcl' in (ROOT/'.xgc2/product.yml').read_text().splitlines()
    check=(ROOT/'.github/scripts/check-install.sh').read_text()
    assert 'roslisp-smoke.lisp' in check and 'xgc-ros-noetic_${XGC2_DEB_VERSION}_${TARGET_ARCH}.deb' in check
    assert '-y "${deb[0]}"' in check
    assert '--no-download' not in check
    build=(ROOT/'.xgc2/scripts/build.sh').read_text()
    assert 'install --download-only --no-install-recommends --no-remove -y /debs/*.deb' in build
    assert '--network none "$runtime" bash /test/check-install.sh' in build
    assert 'python3-yaml' in (ROOT/'apt-host.txt').read_text().splitlines()
    assert 'python3 -IB /checks/select-noetic.py installed /opt/ros/noetic' in check
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp).resolve()
        mounts=re.findall(r'-v "\$PWD/(scripts/[^:]+):(/checks/[^:]+):ro"',build)
        assert len(mounts)==2
        (root/'checks').mkdir()
        for src,dest in mounts:
            assert dest=='/checks/'+Path(src).name
            (root/dest[1:]).write_bytes((ROOT/src).read_bytes())
        prefix=root/'opt/ros/noetic'
        for name in ('mavros','vrpn_client_ros','joint_state_controller','controller_manager',
                     'rospy','rosbag','rviz','urdfdom_py','media_export','rosbag_migration_rule'):
            path=prefix/'share'/name
            path.mkdir(parents=True)
            (path/'package.xml').touch()
        command=[sys.executable,'-IBS',root/'checks/select-noetic.py','installed',prefix]
        subprocess.run(command,cwd=root,check=True)
        (prefix/'share/control_msgs').mkdir()
        result=subprocess.run(command,cwd=root,capture_output=True,text=True)
        assert result.returncode and 'Excluded installed package control_msgs' in result.stderr
    review=json.loads((ROOT/'media/records.json').read_bytes())
    assert len(review['files'])==88
    inventory=json.loads((ROOT/'scripts/roslisp/inventory.json').read_bytes())
    assert len(inventory['keep'])==17 and len(inventory['exclude'])==28
    for name,expected in inventory['documents'].items():
        assert r.digest((ROOT/'scripts/roslisp'/name).read_bytes())=='sha256:'+expected
    raw=(ROOT/'.github/workflows/build.yml').read_text()
    index, rest = raw.split('\n  parts:\n')
    parts, deb = rest.split('\n  deb:\n')
    assert 'needs: index' in parts and 'needs: parts' in deb
    assert all('fail-fast: false' in job for job in (parts, deb))
    assert raw.count('persist-credentials: false') == 3 and 'secrets.' not in raw
    upload='actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a'
    download='actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333'
    assert parts.count(upload)==deb.count(upload)==1 and deb.count(download)==2
    assert parts.rstrip().endswith('retention-days: 1') and 'retention-days: 14\n' in deb
    assert 'debs/' not in parts and '.ci/build-manifests' not in parts
    assert 'noetic-part/manifest.json' in parts and 'noetic-part/part.tar.zst' in parts
    assert 'debs/*.deb' in deb and '.ci/build-manifests/*.json' in deb
    assert all(s not in raw for s in ('run-id:', 'github-token:', 'merge-multiple:', 'overwrite:', 'continue-on-error:'))
    for arch,runner in [('amd64','ubuntu-24.04'),('arm64','ubuntu-24.04-arm')]:
        row='architecture: '+arch+'\n            runner: '+runner+'\n'
        assert parts.count(row)==2 and deb.count(row)==1
        for part in ['ros','gazebo']:
            assert row+'            component: '+part+'\n' in parts
            assert 'steps.stage.outputs.'+part+'_'+arch in parts
            assert "needs.parts.outputs[format('"+part+"_{0}', matrix.architecture)]" in deb
    assert 'XGC_NOETIC_PART: join' in deb and 'XGC_NOETIC_PART: ${{ matrix.component }}' in parts
    assert parts.count('github.run_id') == 1 and deb.count('github.run_id') == 2
    assert 'github.run_attempt' in parts and 'github.run_attempt' not in deb
    assert 'ROS_BUILD_JOBS=4' in build and 'GAZEBO_BUILD_JOBS=4' in build
    assert 'mavgen.lock' in (ROOT/'bootstrap.sh').read_text()
    assert './gazebo/bootstrap.sh fetch' not in (ROOT/'bootstrap.sh').read_text()
    assert build.count('./bootstrap.sh ci-build') == build.count('./gazebo/bootstrap.sh build') == 1
    assert 'scripts/noetic-part.py unpack' in build and 'scripts/package-deb.sh assemble' in build
    assert len(set(re.findall(r'quay.io/skopeo/stable@sha256:[0-9a-f]{64}', raw+(ROOT/'scripts/check-base.sh').read_text())))==1
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)
        for name in (*r.CONTEXT.values(),'.xgc2/builder.json','.xgc2/build-inputs.json'):
            file=dest/name
            file.parent.mkdir(parents=True,exist_ok=True)
            file.write_bytes((ROOT/name).read_bytes())
        assert r.checked(dest)==lock
        for name in (*r.CONTEXT.values(),'.xgc2/builder.json','.xgc2/build-inputs.json'):
            file=dest/name
            saved=file.read_bytes()
            file.write_bytes(b'{}')
            refused(r.checked,dest)
            file.write_bytes(saved)
    media='application/vnd.oci.image.manifest.v1+json'
    test=copy.deepcopy(lock)
    entries=[]
    for arch in ('amd64','arm64'):
        child=json.dumps({'schemaVersion':2,'mediaType':media,
            'config':{'digest':r.digest(arch.encode()),'size':7},
            'layers':[{'digest':r.digest(b'test'),'size':4}]}).encode()
        test['linux'][arch]=r.digest(child)
        r.verify_child(child,test,arch)
        refused(r.verify_child,child+b'x',test,arch)
        entries.append({'platform':{'os':'linux','architecture':arch},'mediaType':media,
                        'digest':test['linux'][arch],'size':len(child)})
    for items in (entries,entries[:1],entries+[entries[0]]):
        raw=json.dumps({'schemaVersion':2,'mediaType':'application/vnd.oci.image.index.v1+json','manifests':items}).encode()
        test['index']=r.digest(raw)
        if items==entries:
            r.verify_index(raw,test)
            refused(r.verify_index,raw+b'x',test)
        else:
            refused(r.verify_index,raw,test)
    subprocess.run([sys.executable, "-IB", ROOT / "tests/test_parallel_build.py", "--transport"], check=True)
    print('PASS Noble input, two-platform index, build context and handoff contracts')


if __name__=='__main__':
    main()
