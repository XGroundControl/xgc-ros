#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Check or provision optional local GeographicLib data without network access."""
import argparse
import bz2
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tarfile
import tempfile

MANIFEST = Path(__file__).with_name("geodata.json")
ANCHOR = "89e5e10c8934cdf67bfb3a742190ff1ad25aa867a87beb0f828f5cc78f0ae4d8"
MODELS = {"geoids": "egm96-5", "gravity": "egm96", "magnetic": "emm2015"}
PREFIX = "opt/ros/noetic/share/GeographicLib/"


class Refused(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Refused(reason)


def inventory():
    raw = MANIFEST.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == ANCHOR, "data lock changed")
    doc = json.loads(raw)
    require(doc["schema"] == 1 and doc["redistribution"] == "unverified", "invalid review status")
    require({k: v["name"] for k, v in doc["models"].items()} == MODELS, "unsupported model selection")
    rows = {f: item for model in doc["models"].values() for f, item in model["files"].items()}
    require(len(rows) == 7, "incomplete data lock")
    return rows


def folder(path):
    require(".." not in path.parts and path.is_dir(), "expected an existing directory")
    require(not any(p.is_symlink() for p in (path, *path.parents)), "linked directory refused")
    return path.absolute()


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode), "expected a regular file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    current = os.fstat(fd)
    if not stat.S_ISREG(current.st_mode) or not os.path.samestat(info, current):
        os.close(fd)
        raise Refused("file changed during validation")
    return os.fdopen(fd, "rb")


def receive(stream, name, row, stage=None):
    digest = hashlib.sha256()
    remaining = row["size"]
    dest = None
    if stage is not None:
        dest = (stage / name).open("xb")
    try:
        while remaining:
            data = stream.read(min(65536, remaining))
            require(data, "truncated file: " + name)
            digest.update(data)
            if dest is not None:
                dest.write(data)
            remaining -= len(data)
        require(not stream.read(1), "oversized file: " + name)
        require(digest.hexdigest() == row["sha256"], "wrong SHA-256: " + name)
    finally:
        if dest is not None:
            dest.close()


def tree(root, rows, stage=None):
    root = folder(root)
    require({p.name for p in root.iterdir()} == set(MODELS), "expected only the three model directories")
    for group in MODELS:
        group_dir = folder(root / group)
        expected = {f for f in rows if f.startswith(group + "/")}
        require({group + "/" + p.name for p in group_dir.iterdir()} == expected, "model file set mismatch")
        for name in sorted(expected):
            with regular(root / name) as stream:
                receive(stream, name, rows[name], stage)


def archives(root, rows, stage=None):
    root = folder(root)
    for group, model in MODELS.items():
        expected = {f for f in rows if f.startswith(group + "/")}
        limit = sum(rows[f]["size"] for f in expected) + 131072
        with regular(root / (model + ".tar.bz2")) as src:
            require(0 < os.fstat(src.fileno()).st_size <= 33554432, "archive size rejected")
            with bz2.BZ2File(src) as compressed:
                data = compressed.read(limit + 1)
        require(len(data) <= limit, "expanded archive too large")
        seen = set()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
            for entry in archive:
                name = entry.name.removeprefix("./")
                if entry.isdir() and name.rstrip("/") in (".", group):
                    continue
                require(name in expected and name not in seen, "unexpected or duplicate archive member")
                require(entry.isreg() and not entry.issparse() and entry.size == rows[name]["size"],
                        "wrong archive member type or size")
                with archive.extractfile(entry) as stream:
                    receive(stream, name, rows[name], stage)
                seen.add(name)
        require(seen == expected, "archive is incomplete")


def prohibited(name, rows):
    return "GeographicLib" in name.split("/") or name.rsplit("/", 1)[-1] in {
        p.rsplit("/", 1)[-1] for p in rows
    } | {m + ".tar.bz2" for m in MODELS.values()}


def check_unrelated(stream, signatures):
    digest = hashlib.sha256()
    for data in iter(lambda: stream.read(65536), b""):
        digest.update(data)
    require(digest.hexdigest() not in signatures, "renamed model found in package")


def check_staging(root, rows):
    root = folder(root)
    sizes = {item["size"] for item in rows.values()}
    signatures = {item["sha256"] for item in rows.values()}

    def failed(error):
        raise error
    for directory, dirs, names in os.walk(root, followlinks=False, onerror=failed):
        for name in dirs + names:
            require(not prohibited(name, rows), "GeographicLib data is not cleared for packaging")
        for name in names:
            path = Path(directory) / name
            item = path.lstat()
            if stat.S_ISREG(item.st_mode) and item.st_size in sizes:
                with regular(path) as stream:
                    check_unrelated(stream, signatures)


def deb(package, rows, absent=False):
    # Read the filesystem payload only. Never execute package scripts.
    seen = set()
    sizes = {item["size"] for item in rows.values()}
    signatures = {item["sha256"] for item in rows.values()}
    with regular(package) as src:
        fd = src.fileno()
        proc = subprocess.Popen(["dpkg-deb", "--fsys-tarfile", "/proc/self/fd/" + str(fd)],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, pass_fds=(fd,))
        try:
            with proc.stdout, tarfile.open(fileobj=proc.stdout, mode="r|") as payload:
                for entry in payload:
                    name = entry.name.removeprefix("./")
                    if absent:
                        require(not prohibited(name, rows), "GeographicLib data is not cleared for packaging")
                        if entry.isreg() and entry.size in sizes:
                            with payload.extractfile(entry) as stream:
                                check_unrelated(stream, signatures)
                    elif name.startswith(PREFIX):
                        rel = name[len(PREFIX):]
                        if entry.isdir() and rel in MODELS:
                            continue
                        require(rel in rows and rel not in seen and entry.isreg() and not entry.issparse(),
                                "unexpected data entry in package")
                        with payload.extractfile(entry) as stream:
                            receive(stream, rel, rows[rel])
                        seen.add(rel)
                while proc.stdout.read(65536):
                    pass
            require(proc.wait() == 0, "package inspection failed")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    require(absent or seen == set(rows), "package data is incomplete")


def install(root, rows, source=None, archive_dir=None):
    require((source is None) != (archive_dir is None), "choose one input")
    require(root.name not in ("", ".", ".."), "choose a new destination")
    parent = folder(root.parent)
    dest = parent / root.name
    require(not os.path.lexists(dest), "destination already exists")
    with tempfile.TemporaryDirectory(dir=parent) as scratch:
        stage = Path(scratch) / "data"
        stage.mkdir()
        for group in MODELS:
            (stage / group).mkdir()
        if source is not None:
            tree(source, rows, stage)
        else:
            archives(archive_dir, rows, stage)
        tree(stage, rows)
        # Linux renameat2 with RENAME_NOREPLACE publishes a complete tree atomically.
        rename = ctypes.CDLL(None, use_errno=True).renameat2
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        require(rename(-100, os.fsencode(stage), -100, os.fsencode(dest), 1) == 0,
                "atomic installation refused, choose a fresh destination")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="op", required=True)
    verify = modes.add_parser("verify", help="check all seven locally supplied files")
    inputs = verify.add_mutually_exclusive_group(required=True)
    for opt in ("root", "archives", "deb"):
        inputs.add_argument("--" + opt, type=Path)
    add = modes.add_parser("install", help="install into a new directory chosen by the operator")
    add.add_argument("--root", required=True, type=Path)
    origin = add.add_mutually_exclusive_group(required=True)
    origin.add_argument("--source", type=Path)
    origin.add_argument("--archives", type=Path)
    deny = modes.add_parser("check-package", help="reject a staged tree or Debian package containing these data")
    target = deny.add_mutually_exclusive_group(required=True)
    target.add_argument("--root", type=Path)
    target.add_argument("--deb", type=Path)
    args = parser.parse_args(argv)
    try:
        rows = inventory()
        if args.op == "install":
            install(args.root, rows, args.source, args.archives)
        elif args.op == "check-package":
            if args.deb is not None:
                deb(args.deb, rows, absent=True)
            else:
                check_staging(args.root, rows)
            print("No GeographicLib model payloads detected")
            return 0
        elif args.root is not None:
            tree(args.root, rows)
        elif args.archives is not None:
            archives(args.archives, rows)
        else:
            deb(args.deb, rows)
        print("Verified 7 files for egm96-5, egm96 and emm2015")
        return 0
    except Refused as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, EOFError, ValueError, KeyError, tarfile.TarError, AttributeError):
        print("Unable to validate local data", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
