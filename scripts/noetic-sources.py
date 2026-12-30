#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Check, import and document the immutable ROS Noetic source set."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


BASE = Path(__file__).resolve().parents[1]
SPEC_DIGEST = "c579892206932e3fff3723c3d152fd459f99024e6f1d4c78457664c87fb15df7"
REVISIONS_DIGEST = "a73b519c5f817acf40e32157fc4cfb110a88a51d8c0061e4aff408d8de2cf142"
COUNT = 102
PIN = re.compile("[0-9a-f]{40}")
SLUG = re.compile("[a-zA-Z0-9_][a-zA-Z0-9_.-]*")
URL = re.compile(r"https://github[.]com/([A-Za-z0-9_-]+)/([A-Za-z0-9_.-]+)[.]git")
DOC = re.compile(r"(?i)(?:^|/)(?:licen[cs]e|notice|copying|copyright(?:minpack)?|unlicense|third[-_]?party[-_]?notices|readme[.]legal|sil open font license)(?:[._-].*)?$")


class Rejected(ValueError):
    pass


def check(ok, message):
    if not ok:
        raise Rejected(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(doc):
    return (json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode()


def unique(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def read_json(file):
    check(file.is_file() and file.resolve() == file, "missing or linked review input")
    return json.loads(file.read_bytes(), object_pairs_hook=unique)


def load(root):
    import yaml

    spec = root / "upstream.repos"
    lock = read_json(root / ".xgc2/build-inputs.json")
    check(spec.is_file() and spec.resolve() == spec, "missing or linked source list")
    data = spec.read_bytes()
    check(lock["schema"] == "xgc2.noetic-inputs.v1" and lock["spec"] == sha(data) == SPEC_DIGEST,
          "unreviewed source list")
    revisions = lock["revisions"]
    check(sha(encode(revisions)) == REVISIONS_DIGEST, "unreviewed source revisions")
    rows = yaml.safe_load(data)["repositories"]
    check(set(rows) == set(revisions) and len(rows) == COUNT, "source inventory changed")
    for name, row in rows.items():
        check(SLUG.fullmatch(name) and name not in (".", ".."), "unsafe checkout name")
        check(set(row) == {"url", "type", "version"} and row["type"] == "git",
              name + ": unsupported source type")
        origin = URL.fullmatch(row["url"])
        check(origin and origin[2] not in (".", ".."), name + ": unapproved upstream")
        rev = revisions[name]
        check(PIN.fullmatch(rev) and rev != "0" * 40, name + ": invalid commit")
        check(not PIN.fullmatch(str(row["version"])) or row["version"] == rev,
              name + ": pinned commit mismatch")
        row["version"] = rev
    return dict(sorted(rows.items()))


def git(repo, *args, protocol=""):
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
           "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_ALLOW_PROTOCOL": protocol}
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
         "-c", "credential.helper=", "-c", "http.followRedirects=false", "-c", "gc.auto=0",
         "-c", "protocol.allow=never", *args],
        env=env, capture_output=True, timeout=300)
    check(result.returncode == 0, repo.name + ": Git operation failed (" + args[0] + ")")
    return result.stdout


def source_files(repo, rev):
    records = {}
    for raw in git(repo, "ls-tree", "-rz", "--full-tree", rev).split(b"\0"):
        if not raw:
            continue
        metadata, name = raw.split(b"\t", 1)
        mode, kind, oid = metadata.decode("ascii").split()
        path = name.decode("utf-8")
        parts = PurePosixPath(path).parts
        check(parts and not path.startswith("/") and ".." not in parts and ".git" not in parts
              and PurePosixPath(path).as_posix() == path, "invalid source path")
        check((mode in ("100644", "100755", "120000") and kind == "blob") or
              (mode == "160000" and kind == "commit"), "unrecognized source entry")
        records[path] = mode, oid
    check(records, repo.name + ": empty source tree")
    return records


def verify_checkout(repo, row):
    rev = row["version"]
    check(repo.is_dir() and repo.resolve() == repo and (repo / ".git").is_dir()
          and not (repo / ".git").is_symlink(), repo.name + ": missing or linked checkout")
    check(git(repo, "remote", "get-url", "origin").decode().strip() == row["url"],
          repo.name + ": unexpected origin")
    check(git(repo, "rev-parse", "--verify", "HEAD").decode().strip() == rev,
          repo.name + ": unexpected checkout")
    check(git(repo, "cat-file", "-t", rev) == b"commit\n", repo.name + ": missing source object")
    git(repo, "fsck", "--no-dangling", "--no-reflogs")
    check(not git(repo, "status", "--porcelain", "--untracked-files=all", "--ignored=matching"),
          repo.name + ": dirty, ignored or extra input")
    files = source_files(repo, rev)
    for path, (mode, expected) in files.items():
        file = repo / path
        if mode == "160000":
            check(file.is_dir() and not file.is_symlink() and not any(file.iterdir()),
                  repo.name + ": unexpected submodule content")
            continue
        if mode == "120000":
            check(file.is_symlink(), repo.name + ": unexpected source type")
            target = os.readlink(file)
            resolved = file.resolve()
            check(not os.path.isabs(target) and resolved.is_relative_to(repo)
                  and not resolved.is_relative_to(repo / ".git"), repo.name + ": external link")
            data = os.fsencode(target)
        else:
            info = file.lstat()
            check(stat.S_ISREG(info.st_mode) and bool(info.st_mode & stat.S_IXUSR) == (mode == "100755"),
                  repo.name + ": unexpected file mode")
            data = file.read_bytes()
        actual = hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
        if actual != expected:
            # Reconstruct only Git's built-in checkout transforms. geographic_info
            # uses ident and VRPN preserves CRLF for some legacy project files.
            attrs = git(repo, "check-attr", "--cached", "-z", "filter", "ident", "eol", "--", path)
            filter_name, ident, eol = attrs.split(b"\0")[2::3]
            check(mode != "120000" and filter_name == b"unspecified" and
                  (ident == b"set" or eol in (b"lf", b"crlf")) and
                  git(repo, "cat-file", "--filters", rev + ":" + path) == data,
                  repo.name + ": source bytes changed in " + path)
    return files


# Upstream Git objects are verified in full. A multi-package repository
# can contain packages outside this distribution. Only selected paths
# contribute to the build, installed metadata and attribution inventory.
EXCLUDED = {
  "mavros": [
    "test_mavros"
  ],
  "ros_controllers": [
    "ackermann_steering_controller",
    "diff_drive_controller",
    "effort_controllers",
    "four_wheel_steering_controller",
    "gripper_action_controller",
    "joint_trajectory_controller",
    "ros_controllers",
    "rqt_joint_trajectory_controller",
    "velocity_controllers"
  ]
}


def selected(name, path):
    return path.split("/", 1)[0] not in EXCLUDED.get(name, ())


def verify(src, rows):
    check(src.is_dir() and src.resolve() == src, "missing or linked input directory")
    check(set(f.name for f in src.iterdir()) == set(rows), "source directories differ from the lock")
    return {name: {path: spec for path, spec in verify_checkout(src / name, row).items()
                   if selected(name, path)} for name, row in rows.items()}


def clean_destination(path):
    check(not path.exists() and not path.is_symlink() and path.parent.is_dir()
          and path.parent.resolve() == path.parent, "use a fresh destination below an existing directory")


def fetch(src, rows, mirror=None, *, online=False):
    check(bool(mirror) != online, "select a local mirror or explicit online access")
    clean_destination(src)
    if mirror:
        check(mirror.is_dir() and mirror.resolve() == mirror, "invalid mirror")
    with tempfile.TemporaryDirectory(dir=src.parent, prefix=".noetic-import-") as tmp:
        work = Path(tmp) / "src"
        work.mkdir()
        for name, row in rows.items():
            repo = work / name
            repo.mkdir()
            rev = row["version"]
            git(repo, "init", "--template=", "--quiet")
            git(repo, "remote", "add", "origin", row["url"])
            if mirror:
                source = mirror / (name + ".git")
                check(source.is_dir() and source.resolve() == source, name + ": missing local mirror")
                url = source.as_uri()
            else:
                url = row["url"]
            git(repo, "-c", "fetch.fsckObjects=true", "fetch", "--quiet", "--no-recurse-submodules",
                "--no-tags", "--depth=1", "--", url, rev, protocol="file" if mirror else "https")
            check(git(repo, "rev-parse", "FETCH_HEAD").strip().decode() == rev, name + ": source mismatch")
            git(repo, "checkout", "--quiet", "--detach", rev)
            verify_checkout(repo, row)
            print("Verified " + name, flush=True)
        clean_destination(src)
        work.rename(src)

# Keep original bytes. Do not derive a more specific license from a short label.
HEADER = re.compile(
    rb"(?ms)^[ \t]*(?:/\*.*?\*/|<!--.*?-->|(?:^[ \t]*(?://|\#|;|--)[^\n]*(?:\n|$)(?:[ \t]*\r?\n)*)+)"
)
LICENSE_MARKERS = (
    (b"redistribution and use", b"disclaimer", b"possibility of such damage"),
    (b"permission is hereby granted", b"software", b"dealings"),
    (b"licensed under the apache license", b"limitations under the license"),
    (b"free software", b"general public license", b"warranty"),
    (b"mozilla public", b"mozilla.org", b"license"),
)
NONLICENSE = {"", "todo", "unknown", "none", "unspecified", "noassertion"}
SOURCE = re.compile(r"(?i)(?:[.](?:py|cc|hh|cpp|cxx|c|h|hpp|hxx|cmake|msg|srv|xml|sh|rst|md|txt|lisp|js|em|in|java|pl|hxx|proto|cfg))$")


def notice_block(data):
    for match in HEADER.finditer(data):
        block = match.group().strip(b"\r\n")
        lowered = b" ".join(re.sub(rb"(?m)^[ \t]*(?://|#|[*]|;|--)[ \t]*", b"", block).lower().split())
        if b"copyright" in lowered and any(all(word in lowered for word in row) for row in LICENSE_MARKERS):
            return match.start(), block
    return None


def metadata(data, name, path):
    check(b"<!ENTITY" not in data, name + ": unsupported XML entity")
    xml = ET.fromstring(data)
    if xml.tag != "package":
        return None
    labels = [" ".join((node.text or "").split()) for node in xml.findall("license")]
    valid = bool(labels) and all(value.lower() not in NONLICENSE for value in labels)
    fixture = name == "catkin" and path.startswith("test/mock_resources/")
    check(valid or fixture, name + ": package has no explicit license at " + path)
    return {"path": path, "name": xml.findtext("name"), "version": xml.findtext("version"),
            "licenses": labels, "sha256": sha(data), "fixture": fixture}


def display_text(name, path, data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        # These bundled Eigen benchmark headers use Latin-1 for an author's name.
        check(name == "gtsam" and path.startswith("gtsam/3rdparty/Eigen/bench/btl/")
              and set(data) - set(range(128)) == {0xE9}, "unexpected notice encoding")
        return data.decode("iso-8859-1")


def record(repo, name, item, files, out):
    root = out / "licenses" / name
    packages, entries, texts, links = [], [], {}, {}
    for path, (mode, oid) in sorted(files.items()):
        filename = repo / path
        if mode == "160000":
            links[path] = oid
            continue
        if mode == "120000":
            check(not DOC.search(path) and filename.name != "package.xml",
                  name + ": unexpected linked notice or manifest")
            continue
        if filename.name == "package.xml":
            info = metadata(git(repo, "cat-file", "blob", oid), name, path)
            if info:
                packages.append(info)
        if DOC.search(path):
            data = git(repo, "cat-file", "blob", oid)
            check(data.strip() and b"\x00" not in data, name + ": empty or binary license file")
            kind, start = "document", 0
        elif SOURCE.search(path) or mode == "100755":
            with filename.open("rb") as f:
                sample = f.read(32768)
            if b"copyright" not in sample.lower():
                continue
            result = notice_block(sample)
            if not result:
                continue
            # Use the immutable blob, including any unexpanded Git identifiers.
            original = git(repo, "cat-file", "blob", oid)
            result = notice_block(original[:32768])
            check(result, name + ": unrecognized source notice")
            start, data = result
            kind = "header"
        else:
            continue
        digest = sha(data)
        entries.append({"path": path, "kind": kind, "gitBlob": oid,
                        "offset": start, "bytes": len(data), "sha256": digest})
        texts.setdefault(digest, data)
    active = [p for p in packages if not p["fixture"]]
    check(active or entries, name + ": no license evidence")
    evidence = "document" if any(e["kind"] == "document" for e in entries) else (
        "header" if entries else "declaration-only")
    root.mkdir(parents=True)
    for digest, text in texts.items():
        (root / (digest + ".txt")).write_bytes(text)
    details = [name, item["url"], "Commit " + item["version"], "Evidence: " + evidence]
    for pkg in active:
        details.append(pkg["path"] + "  " + ", ".join(pkg["licenses"]))
    if evidence == "declaration-only":
        details.append("No separate license text was found. Review the upstream terms before redistribution.")
        for pkg in active:
            original = git(repo, "cat-file", "blob", files[pkg["path"]][1])
            (root / (pkg["sha256"] + ".xml")).write_bytes(original)
    for digest, data in texts.items():
        origin = next(e["path"] for e in entries if e["sha256"] == digest)
        details.extend(["", origin, display_text(name, origin, data).strip("\r\n")])
    return ({"url": item["url"], "commit": item["version"], "evidence": evidence,
             "packages": packages, "notices": entries, "gitlinks": links},
            "\n".join(details))


def licenses(src, rows, out, *, require_full_text=False):
    clean_destination(out)
    check(not out.is_relative_to(src), "license destination must be outside the source tree")
    listing = verify(src, rows)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".noetic-evidence-") as tmp:
        stage = Path(tmp) / "review"
        stage.mkdir()
        sources = {}
        sections = [
            "ROS Noetic source notices",
            "Upstream declarations and texts are preserved by source. The manifest maps all extracted "
            "texts to their original files and byte offsets. This report does not grant new rights.",
        ]
        for name, row in rows.items():
            sources[name], text = record(src / name, name, row, listing[name], stage)
            sections.append(text)
        count = Counter(s["evidence"] for s in sources.values())
        incomplete = [name for name, row in sources.items() if row["evidence"] == "declaration-only"]
        content = ("\n\n".join(sections) + "\n").encode()
        (stage / "NOTICE").write_bytes(content)
        manifest = {"schema": "noetic.source-notices.v1", "sources": sources,
                    "counts": dict(count), "declarationOnly": incomplete, "noticeSHA256": sha(content)}
        (stage / "manifest.json").write_bytes(encode(manifest))
        clean_destination(out)
        stage.rename(out)
    print(json.dumps({"counts": dict(count), "declarationOnly": incomplete}, sort_keys=True))
    if incomplete:
        print("Review required for upstream declarations without separate text.", file=sys.stderr)
    check(not require_full_text or not incomplete, "declaration-only sources require review")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "import-spec", "fetch", "verify", "licenses"))
    parser.add_argument("--root", type=Path, default=BASE)
    parser.add_argument("--src", type=Path)
    fetch_mode = parser.add_mutually_exclusive_group()
    fetch_mode.add_argument("--mirror", type=Path)
    fetch_mode.add_argument("--online", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--require-full-text", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    src = args.src.absolute() if args.src else root / "src"
    if (args.online or args.mirror) and args.action != "fetch":
        parser.error("--online and --mirror apply only to fetch")
    if (args.output or args.require_full_text) and args.action != "licenses":
        parser.error("--output and --require-full-text apply only to licenses")
    if args.action == "licenses" and not args.output:
        parser.error("licenses requires --output")
    if args.action in ("check", "import-spec") and args.src:
        parser.error("--src requires fetch, verify or licenses")
    rows = load(root)
    if args.action == "import-spec":
        sys.stdout.buffer.write(encode({"repositories": rows}))
    elif args.action == "fetch":
        fetch(src, rows, args.mirror.absolute() if args.mirror else None, online=args.online)
    elif args.action == "verify":
        verify(src, rows)
        print(f"Verified {len(rows)} locked source trees.")
    elif args.action == "licenses":
        licenses(src, rows, args.output.absolute(), require_full_text=args.require_full_text)
    else:
        print(f"Checked {len(rows)} locked revisions. No build or license approval implied.")


if __name__ == "__main__":
    import yaml

    try:
        main()
    except Rejected as exc:
        raise SystemExit("Source verification failed: " + str(exc))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError,
            ET.ParseError, yaml.YAMLError, RuntimeError) as exc:
        raise SystemExit("Source verification failed: " + type(exc).__name__)
