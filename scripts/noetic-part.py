# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Transfer only staged runtime files and notices between native jobs in one run."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import notices
import recipe

LIMIT = 4 * 1024**3
ARCHIVE = "part.tar.zst"
FONT = "share/gazebo-11/media/fonts/DejaVuSans.ttf"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def regular(path):
    require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
            "Expected an unlinked regular file")
    return path


def sha(path):
    with regular(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def directory(path):
    require(path.resolve() == path and path.is_dir(), "Expected a plain directory")
    return path


def identity(part, attempt):
    env = os.environ
    lock = recipe.checked(ROOT)
    arch = env["TARGET_ARCH"]
    run = env["GITHUB_RUN_ID"]
    require(arch in ("arm64", "amd64") and re.fullmatch("[1-9][0-9]*", run), "Invalid runner")
    require(isinstance(attempt, str) and re.fullmatch("[1-9][0-9]*", attempt)
            and 1 <= int(attempt) <= int(env["GITHUB_RUN_ATTEMPT"]), "Invalid producer attempt")
    require(re.fullmatch("[a-f0-9]{40}", env["GITHUB_SHA"]), "Invalid source")
    return {
        "schema": "noetic.part.v1", "component": part, "architecture": arch,
        "repository": env["GITHUB_REPOSITORY_ID"], "run": run, "attempt": attempt,
        "source": env["GITHUB_SHA"], "gazebo": lock["gazebo"],
        "version": env["XGC2_DEB_VERSION"], "base": lock["linux"][arch],
        "locks": {name: sha(ROOT / ".xgc2" / name)
                  for name in ("builder.json", "build-inputs.json", "notices.json", "product.yml")},
    }


def review(root, part):
    require({p.name for p in directory(root).iterdir()} == {"doc", "prefix"}, "Unknown part content")
    prefix, doc = directory(root / "prefix"), directory(root / "doc")
    names = {"LICENSE", "NOTICE", "build-packages.tsv", part}
    source = ROOT if part == "ros" else ROOT / "gazebo"
    for name in ("LICENSE", "NOTICE"):
        require(sha(doc / name) == sha(source / name), "Changed source notice")
    regular(doc / "build-packages.tsv")
    if part == "ros":
        names.update(("roslisp", "ros-assets", "ros-declarations", "copyright"))
        for name in ("roslisp", "ros-assets", "ros-declarations"):
            directory(doc / name)
        regular(doc / "copyright")
        regular(prefix / "setup.bash")
        require(not (prefix / "opt").is_symlink() and not os.path.lexists(prefix / "opt/gazebo"),
                "ROS must not provide Gazebo")
    else:
        names.add("runtime-assets.json")
        report = recipe.read(regular(doc / "runtime-assets.json").read_bytes())
        require(report["profile"] == "headless" and report["triplet"] == {
            "amd64": "x86_64-linux-gnu", "arm64": "aarch64-linux-gnu"}[os.environ["TARGET_ARCH"]],
            "Unexpected Gazebo profile")
        require(os.access(prefix / "bin/gzserver", os.X_OK) and not os.path.lexists(prefix / FONT),
                "Gazebo runtime mismatch")
    require({p.name for p in doc.iterdir()} == names, "Unexpected documentation")
    expected = recipe.read((ROOT / ".xgc2/notices.json").read_bytes())
    require(notices.inventory(directory(doc / part)) == expected[part], "Upstream notice mismatch")


def stage(part, pkg, dest):
    prefix = directory(pkg / "opt/ros/noetic")
    doc = directory(pkg / "usr/share/doc/xgc-ros-noetic")
    if part == "gazebo":
        prefix = directory(prefix / "opt/gazebo")
        # Never carry an absolute link in an artifact. Assembly recreates the
        # one reviewed system-font link inside the Debian staging directory.
        font = directory((prefix / FONT).parent) / "DejaVuSans.ttf"
        require(os.readlink(font) == "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "Unexpected font")
        font.unlink()
    dest.mkdir()
    prefix.rename(dest / "prefix")
    doc.rename(dest / "doc")
    review(dest, part)


def valid_name(name):
    path = PurePosixPath(name)
    require(len(name) <= 4096 and path.parts and path.parts[0] in ("prefix", "doc")
            and ".." not in path.parts and str(path) == name and "\\" not in name
            and name.isprintable(), "Noncanonical part path")
    return path


def links(root, items):
    prefix = root / "prefix"
    for path, value in items:
        require(path.is_relative_to(prefix) and value and not value.startswith("/")
                and "\\" not in value and value.isprintable(), "Unsafe part link")
        # All ordinary files and directories already exist. No subsequent
        # extraction can follow the link or change one of its ancestors.
        path.symlink_to(value)
    for path, _ in items:
        require(path.resolve(strict=True).is_relative_to(prefix), "Escaping or dangling link")


def record(hashes, entry, digest):
    branch = entry.name.split("/", 1)[0]
    hashes[branch].update(encode([entry.name, entry.mode, entry.size, entry.linkname, digest]) + b"\n")


def hashes():
    return {key: hashlib.sha256() for key in ("prefix", "doc")}


def write_tree(root, stream):
    digests = hashes()
    size = 0
    with tarfile.open(mode="w|", fileobj=stream, format=tarfile.PAX_FORMAT) as tar:
        for count, file in enumerate(sorted(root.rglob("*")), 1):
            name = str(file.relative_to(root))
            valid_name(name)
            st = file.lstat()
            require(count <= 200000 and not st.st_mode & 0o7000, "Unexpected part file or mode")
            entry = tarfile.TarInfo(name)
            entry.mode = 0o755
            digest = ""
            if stat.S_ISDIR(st.st_mode):
                entry.type = tarfile.DIRTYPE
                tar.addfile(entry)
            elif stat.S_ISLNK(st.st_mode):
                require(name.startswith("prefix/") and file.resolve(strict=True).is_relative_to(root / "prefix"),
                        "Unexpected link destination")
                entry.type = tarfile.SYMTYPE
                entry.linkname = os.readlink(file)
                require(not os.path.isabs(entry.linkname), "Absolute link")
                tar.addfile(entry)
            else:
                regular(file)
                size += st.st_size
                require(size <= LIMIT, "Oversized component")
                entry.size = st.st_size
                entry.mode = 0o755 if st.st_mode & 0o111 else 0o644
                digest = sha(file)
                with file.open("rb") as data:
                    tar.addfile(entry, data)
            record(digests, entry, digest)
    return {k: h.hexdigest() for k, h in digests.items()}


def read_tree(root, stream):
    directory(root)
    require(not list(root.iterdir()), "Refusing to merge or replace component files")
    digests = hashes()
    seen, pending, size = set(), [], 0
    with tarfile.open(mode="r|", fileobj=stream) as tar:
        for entry in tar:
            path = root / valid_name(entry.name)
            require(entry.name not in seen and len(seen) < 200000, "Duplicate or oversized file list")
            seen.add(entry.name)
            directory(path.parent)
            require(entry.mode in (0o644, 0o755) and not entry.issparse()
                    and (entry.isreg() or not entry.size) and (entry.issym() or not entry.linkname),
                    "Unexpected tar metadata")
            digest = ""
            if entry.isdir():
                path.mkdir()
            elif entry.issym():
                pending.append((path, entry.linkname))
            else:
                size += entry.size
                require(entry.type == tarfile.REGTYPE and 0 <= entry.size <= size <= LIMIT, "Invalid regular file")
                with path.open("xb") as out:
                    shutil.copyfileobj(tar.extractfile(entry), out, 1024**2)
                path.chmod(entry.mode)
                digest = sha(path)
            record(digests, entry, digest)
    links(root, pending)
    return {k: h.hexdigest() for k, h in digests.items()}


def pack(part, src, dest):
    review(src, part)
    ident = identity(part, os.environ["GITHUB_RUN_ATTEMPT"])
    dest.mkdir()
    archive = dest / ARCHIVE
    with archive.open("xb") as fp, subprocess.Popen(
            ["zstd", "-q", "-T2", "-6", "-c"], stdout=fp, stdin=subprocess.PIPE) as zstd:
        with zstd.stdin:
            digests = write_tree(src, zstd.stdin)
        require(zstd.wait() == 0, "Compression failed")
    manifest = dest / "manifest.json"
    manifest.write_bytes(encode({"identity": ident, "trees": digests, "sha256": sha(archive)}))
    receipt = {"attempt": ident["attempt"], "manifest": sha(manifest)}
    key = part + "_" + ident["architecture"]
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="ascii") as output:
        print(key + "=" + encode(receipt).decode("ascii"), file=output)


def unpack(part, src, dest):
    receipt = recipe.read(os.environ["XGC_" + part.upper() + "_RECEIPT"])
    require(set(receipt) == {"attempt", "manifest"}, "Missing producer receipt")
    ident = identity(part, receipt["attempt"])
    require({p.name for p in directory(src).iterdir()} == {ARCHIVE, "manifest.json"}, "Unexpected artifact files")
    manifest = regular(src / "manifest.json")
    require(manifest.stat().st_size <= 16384 and sha(manifest) == receipt["manifest"], "Manifest mismatch")
    doc = recipe.read(manifest.read_bytes())
    require(set(doc) == {"identity", "trees", "sha256"} and doc["identity"] == ident,
            "Component, architecture, source, recipe or workflow run mismatch")
    archive = regular(src / ARCHIVE)
    require(archive.stat().st_size <= LIMIT and sha(archive) == doc["sha256"], "Archive digest mismatch")
    require(not os.path.lexists(dest), "Cannot replace a component")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp) / "component"
        root.mkdir()
        with subprocess.Popen(["zstd", "-q", "-d", "-M128MB", "-c", "--", str(archive)],
                              stdout=subprocess.PIPE) as zstd:
            with zstd.stdout:
                actual = read_tree(root, zstd.stdout)
                require(not zstd.stdout.read(10241).strip(b"\0"), "Unexpected trailing data")
            require(zstd.wait() == 0 and actual == doc["trees"], "Runtime or notice hash mismatch")
        review(root, part)
        root.rename(dest)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["stage", "pack", "unpack"])
    p.add_argument("component", choices=["ros", "gazebo"])
    p.add_argument("src", type=Path)
    p.add_argument("dest", type=Path)
    args = p.parse_args()
    {"stage": stage, "pack": pack, "unpack": unpack}[args.action](
        args.component, args.src.absolute(), args.dest.absolute())
