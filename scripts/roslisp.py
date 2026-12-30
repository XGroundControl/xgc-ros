#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Stage or verify the two source-distributed XML libraries used by roslisp."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent / "roslisp"
LOCK = "8d61cc8354614d02f4a61b4f9bab0526228442f3130b5774b67bb5e8dc7ac9f4"
MODULES = ("s-xml", "s-xml-rpc")


def check(value, message):
    if not value:
        raise ValueError(message)


def directory(path):
    check(path.is_dir() and path.resolve() == path, f"Linked or missing directory {path.name}")


def checked(path, expected):
    check(path.is_file() and path.resolve() == path and path.stat().st_nlink == 1,
          f"Invalid component file {path.name}")
    data = path.read_bytes()
    check(hashlib.sha256(data).hexdigest() == expected, f"Changed component file {path.name}")
    return data


def inspect(base, expected):
    """Check all entries, including empty directories. Never follow a link."""
    dirs = {Path(key).parent.as_posix() for key in expected}
    seen = set()
    found = set()
    for module in MODULES:
        stack = [base / module]
        while stack:
            folder = stack.pop()
            directory(folder)
            found.add(folder.relative_to(base).as_posix())
            for path in folder.iterdir():
                key = path.relative_to(base).as_posix()
                if path.is_dir():
                    check(key in dirs, f"Unexpected folder {key}")
                    stack.append(path)
                else:
                    check(key in expected, f"Unexpected file {key}")
                    checked(path, expected[key])
                    seen.add(key)
    check(found == dirs and seen == set(expected), "Incomplete Lisp source tree")


def run(root, stage):
    directory(root)
    check(not stage or root != Path("/"), "Staging needs a package root")
    base = root / "opt/ros/noetic/share/roslisp"
    doc = root / "usr/share/doc/xgc-ros-noetic"
    directory(base)
    directory(doc)
    manifest = checked(HERE / "inventory.json", LOCK)
    lock = json.loads(manifest)
    keep = lock["keep"]
    for name, digest in lock["context"].items():
        checked(base / name, digest)
    texts = {name: checked(HERE / name, digest) for name, digest in lock["documents"].items()}
    texts["inventory.json"] = manifest
    block = b"\n" + b"\n".join(texts[key] for key in ("NOTICE", "LLGPL.txt", "LGPL-2.1-only.txt"))
    rights = doc / "copyright"
    check(rights.is_file() and rights.resolve() == rights and rights.stat().st_nlink == 1,
          "Missing or linked package copyright")
    dest = doc / "roslisp"
    if stage:
        notice = checked(doc / "ros-assets/LLGPL_NOTICE", lock["noticeSHA256"])
        before = rights.read_bytes()
        check(notice in before and block not in before, "Missing or repeated Lisp notices")
        check(not dest.exists() and not dest.is_symlink(), "Lisp documentation already staged")
        # The media gate may already have excluded the five RPC test files.
        omit = lock["exclude"].copy()
        tests = base / "s-xml-rpc/test"
        if not tests.exists() and not tests.is_symlink():
            omit = {k: v for k, v in omit.items() if not k.startswith("s-xml-rpc/test/")}
        inspect(base, {**keep, **omit})
        for name in omit:
            (base / name).unlink()
        for folder in {Path(k).parent for k in omit}:
            if len(folder.parts) > 1:
                (base / folder).rmdir()
        dest.mkdir()
        for name, data in texts.items():
            (dest / name).write_bytes(data)
        with rights.open("ab") as stream:
            stream.write(block)
    inspect(base, keep)
    directory(dest)
    check({p.name for p in dest.iterdir()} == set(texts), "Unexpected Lisp documentation")
    for name, data in texts.items():
        checked(dest / name, hashlib.sha256(data).hexdigest())
    notice = checked(doc / "ros-assets/LLGPL_NOTICE", lock["noticeSHA256"])
    body = rights.read_bytes()
    check(notice in body and body.count(block) == 1, "Incomplete package copyright")
    print("PASS roslisp, 17 original files and both license texts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["stage", "verify"])
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    run(args.root.absolute(), args.action == "stage")
