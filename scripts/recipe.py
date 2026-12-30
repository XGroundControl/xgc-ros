#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Validate a two-platform Ubuntu index and the small build context."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SHA = re.compile(r"sha256:[a-f0-9]{64}")
SUITE = "docker.io/library/ubuntu"
CONTEXT = {"Dockerfile":"ci/Dockerfile","ros.txt":"apt-host.txt","gazebo.txt":"gazebo/apt-host.txt"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate key")
        result[key] = value
    return result


def read(raw):
    return json.loads(raw, object_pairs_hook=unique)


def checked(root, *, inspect_only=False):
    raw = (root/".xgc2/builder.json").read_bytes()
    inputs=read((root/".xgc2/build-inputs.json").read_bytes())
    require(inputs['builder']=={'kind':'local-recipe','sha256':digest(raw)[7:]}, 'Builder recipe changed')
    lock = read(raw)
    require(set(lock) == {"schema","image","index","linux","context","gazebo","release"}, "Unknown lock")
    require(lock["schema"] == "noetic.local-builder.v1" and lock["image"] == SUITE, "Unsupported base")
    require(set(lock["linux"]) == {"amd64","arm64"}, "Expected both Linux architectures")
    hashes = [lock["index"], *lock["linux"].values()]
    require(len(set(hashes)) == 3 and all(SHA.fullmatch(h) and h != "sha256:"+"0"*64 for h in hashes),
            "Invalid platform digest")
    require(set(lock["context"]) == set(CONTEXT), "Invalid build inputs")
    for name, rel in CONTEXT.items():
        if inspect_only and rel.startswith("gazebo/"):
            continue
        path = root/rel
        require(path.resolve() == path and digest(path.read_bytes()) == lock["context"][name], "Input changed: " + rel)
    require(re.fullmatch("[0-9a-f]{40}", lock["gazebo"]) and lock["gazebo"] != "0"*40, "Missing Gazebo source pin")
    require(lock["release"]=="24.04", "Wrong Ubuntu release")
    return lock


def verify_index(raw, lock):
    if digest(raw) != lock["index"] and raw.endswith(b"\n"):
        raw = raw[:-1]
    require(digest(raw) == lock["index"], "Index digest mismatch")
    index = read(raw)
    require(index["schemaVersion"] == 2 and index["mediaType"] in (
        "application/vnd.oci.image.index.v1+json","application/vnd.docker.distribution.manifest.list.v2+json"),
        "Expected an image index")
    found = {}
    for item in index["manifests"]:
        platform = item["platform"]
        arch = platform["architecture"]
        if platform["os"] == "linux" and arch in lock["linux"]:
            require(arch not in found and item["size"] > 0, "Ambiguous platform")
            require(platform.get("variant","") in (("", "v8") if arch == "arm64" else ("",)), "Wrong variant")
            require(item["mediaType"] in ("application/vnd.oci.image.manifest.v1+json",
                    "application/vnd.docker.distribution.manifest.v2+json"),"Wrong child type")
            found[arch] = item["digest"]
    require(found == lock["linux"], "Index platform mismatch")


def verify_child(raw, lock, arch):
    expected = lock["linux"][arch]
    if digest(raw) != expected and raw.endswith(b"\n"):
        raw=raw[:-1]
    require(digest(raw)==expected, "Child digest mismatch")
    child=read(raw)
    require(child["schemaVersion"]==2 and child["mediaType"] in (
        "application/vnd.oci.image.manifest.v1+json","application/vnd.docker.distribution.manifest.v2+json"),
        "Invalid child manifest")
    require(child["layers"] and isinstance(child["layers"],list), "No layers")
    for blob in [child["config"], *child["layers"]]:
        require(SHA.fullmatch(blob["digest"]) and blob["size"]>0 and "urls" not in blob, "Invalid child blob")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action", choices=["check","base","image","index","manifest","context","gazebo"])
    parser.add_argument("--arch", choices=["amd64","arm64"])
    parser.add_argument("--out", type=Path)
    args=parser.parse_args()
    lock=checked(ROOT, inspect_only=args.action in {"base","index","image","manifest"})
    if args.action == "index":
        verify_index(sys.stdin.buffer.read(4*1024**2+1),lock)
    elif args.action == "manifest":
        require(args.arch in lock["linux"],"Select a platform")
        verify_child(sys.stdin.buffer.read(4*1024**2+1),lock,args.arch)
    elif args.action == "base":
        print(SUITE+"@"+lock["index"])
    elif args.action == "image":
        require(args.arch in lock["linux"],"Choose a native architecture")
        print(SUITE+"@"+lock["linux"][args.arch])
    elif args.action == "gazebo":
        print(lock["gazebo"])
    elif args.action == "context":
        require(args.out and not args.out.exists(), "Select a fresh build context")
        args.out.mkdir()
        for name,rel in CONTEXT.items():
            data=(ROOT/rel).read_bytes()
            require(digest(data)==lock["context"][name], "Input changed")
            (args.out/name).write_bytes(data)


if __name__=="__main__":
    main()
