#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Check package media bytes and install the pinned upstream notices."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORDS = "9b07ae539d0c7f0f067480958f5bd1f630c5a5d58e5266ca3f48cf49905f02d1"
NOTICE = "31d1e55f269604b825b26a83f6c79882cd3b696cb07103855c2304010ecb0aa8"
UPSTREAM = "b3ed894d6e89b119c449725af4482bab49ec79f38b46c0ac9d3acaf46faa18b1"
OMIT = frozenset([
    "share/qt_gui/resource/ros_org_vertical.png",
    "share/rqt_gui/resource/rqt.png",
])


def checked(path, digest):
    if path.resolve() != path or not path.is_file():
        raise SystemExit("Missing or linked media file: " + path.name)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise SystemExit("Media digest mismatch: " + path.name)
    return data


def collect(prefix, review):
    if prefix.resolve() != prefix or review.resolve() != review:
        raise SystemExit("Use real staging directories")
    records = checked(ROOT / "media/records.json", RECORDS)
    notice = checked(ROOT / "media/MEDIA_NOTICE", NOTICE)
    source = json.loads(checked(review / "assets.json", UPSTREAM))
    expected = {key: row for key, row in source["files"].items()
                if row["category"].endswith("-package-review")}
    files = json.loads(records)["files"]
    if len(files) != 88 or set(files) != set(expected):
        raise SystemExit("Media inventory changed")
    for path, item in files.items():
        if item["sha256"] != expected[path]["sha256"]:
            raise SystemExit("Upstream record changed")
        if path in OMIT:
            if (prefix / path).exists() or (prefix / path).is_symlink():
                raise SystemExit("Unexpected excluded asset")
        else:
            checked(prefix / path, item["sha256"])
    for name, data in (("MEDIA_NOTICE", notice), ("records.json", records)):
        with (review / name).open("xb") as output:
            output.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", required=True, type=Path)
    parser.add_argument("--review", required=True, type=Path)
    args = parser.parse_args()
    collect(args.prefix.absolute(), args.review.absolute())
