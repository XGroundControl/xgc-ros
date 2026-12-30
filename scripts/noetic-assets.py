#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Screen ROS media against the reviewed source trees. Gazebo has its own review."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("noetic_sources", HERE / "noetic-sources.py")
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
check = s.check
MEDIA = set("""b64 base64 ttf ttc otf otc eot pfb pfa woff woff2 bdf pcf fon fnt fontdef
png jpg jpeg jpe gif svg svgz bmp tga webp ico icns tif tiff xpm xcf dds pgm ppm pnm
mp3 m4a aiff aif wav ogg ogv opus mp2 flac mid midi aac au wma mp4 mpg mpeg mkv mov avi webm
dae obj stl mesh material fbx blend glb gltf qrc bag world sdf urdf xacro ply pcd wrl
3ds kmz kml usd usdz usda usdc bsp osg glsl frag vert geom program""".split())
FONT = "ogre_media/fonts/liberation-sans"
OFL = FONT + "/SIL Open Font License.txt"
SELECT = ("share/rviz/ogre_media/fonts/ogre1.9.fontdef", "share/rviz/ogre_media/fonts/ogre1.10.fontdef")
REVIEW_SHA256 = "b3ed894d6e89b119c449725af4482bab49ec79f38b46c0ac9d3acaf46faa18b1"
EXCLUDED = "opt/gazebo/"
EXTERNAL = "share/GeographicLib/"
FIXTURE = "share/roslisp/s-xml-rpc/test/"
OCTOVIS = "bin/octovis"
OMITTED = {
    "share/qt_gui/resource/ros_org_vertical.png": "67c11eb10348a06a51d18c1a2758b54d01d05711ed5dfb2709e9d133f7cdb174",
    "share/rqt_gui/resource/rqt.png": "5e692b0507e19de1da971a52f6435e70b6d1d59504ea4d7866692131323caf81",

}
MARK = b"\x89PNG\r\n\x1a\n"


def media(path):
    return path.lower().rpartition(".")[-1] in MEDIA or path.startswith(
        ("share/rviz/icons/", "share/rviz/images/", "share/rviz/ogre_media/", "share/rqt_robot_dashboard/images/"))


def ident(src, origin):
    file = src / origin
    check(file.is_file() and file.resolve() == file, "missing or linked asset input")
    data = file.read_bytes()
    return {"source": origin, "sha256": s.sha(data), "size": len(data)}


def build_review(src, rows, target):
    inputs = s.verify(src, rows)
    catalog = {}
    rights = {}
    embedded = {}
    note = ["ROS Noetic media notices", "The upstream terms below apply to the specified materials. "
            "See the ROS source notices for package-level terms and additional attributions."]
    target.mkdir()
    (target / "licenses").mkdir()

    def preserve(origin, label, lines=None, section=note):
        item = ident(src, origin)
        data = (src / origin).read_bytes()
        if lines:
            first, last = lines
            data = b"".join(data.splitlines(keepends=True)[first - 1:last])
            item["lines"] = [first, last]
        check(data.strip(), "empty upstream notice")
        item["extractedSHA256"] = s.sha(data)
        rights[origin] = item
        repo, path = origin.split("/", 1)
        reference = rows[repo]["url"].removesuffix(".git") + "/blob/" + rows[repo]["version"] + "/" + path.replace(" ", "%20")
        section.extend([label, reference, data.decode("utf-8").strip()])
        (target / "licenses" / (s.sha(data) + ".txt")).write_bytes(data)

    preserve("rviz/README.md", "RViz icons and graphics, including Tango icons", (18, 61))
    preserve("rviz/" + OFL, "Liberation Sans fonts. Preserve the reserved font names and the SIL terms.")
    preserve("rviz/LICENSE", "RViz package license")
    preserve("octomap/octovis/src/icons/LICENSE.txt", "Oxygen icons embedded by the OctoVis Qt resource collection")
    preserve("octomap/octovis/src/icons/lgpl-3.0.txt", "Oxygen icon license text")
    preserve("mavros/LICENSE-GPLv3.txt", "GNU General Public License text incorporated by LGPL version 3")
    preserve("octomap/octovis/LICENSE.txt", "OctoVis viewer license")
    note.append("Other RQt and Qt graphics have package-level license declarations. "
                "No independent rights to names, logos or trademarks are granted here.")


    declarations = ["Lisp XML component notices",
                    "The upstream sources refer to the Lisp Lesser General Public License. "
                    "These declarations retain the original preamble reference. "
                    "The upstream trees do not include the full preamble."]
    for module in ("s-xml", "s-xml-rpc"):
        paths = [module + "/" + module + ".asd"]
        paths.extend(sorted(path for path in inputs["roslisp"]
                            if path.startswith(module + "/src/") and path.endswith(".lisp")))
        for path in paths:
            origin = "roslisp/" + path
            lines = (src / origin).read_bytes().splitlines()[:30]
            first = next((i for i, line in enumerate(lines, 1) if b"Copyright" in line), 0)
            last = next((i for i, line in enumerate(lines, 1) if b"LLGPL" in line and b"preamble" in line), 0)
            check(0 < first < last, "missing upstream Lisp declaration")
            preserve(origin, path, (first, last), declarations)
    lisp = ("\n\n".join(declarations) + "\n").encode()
    (target / "LLGPL_NOTICE").write_bytes(lisp)
    fixtures = {"share/roslisp/" + path: ident(src, "roslisp/" + path)
                for path in inputs["roslisp"] if path.startswith("s-xml-rpc/test/")}
    check(len(fixtures) == 5 and FIXTURE + "test.b64" in fixtures, "unexpected Lisp fixture inventory")

    def add(source, path, category):
        check(path not in catalog, "duplicate installed asset path")
        catalog[path] = {**ident(src, source), "category": category}

    for path in inputs["rviz"]:
        if not path.startswith(("icons/", "images/", "ogre_media/")):
            continue
        if path.startswith(FONT + "/"):
            cat = "font-terms" if path == OFL else "font-ofl-1.1"
        elif path.startswith(("icons/", "images/", "ogre_media/textures/")):
            cat = "rviz-graphics-dedication"
        elif path.startswith("ogre_media/models/"):
            cat = "rviz-geometry-package-review"
        else:
            cat = "rviz-render-support"
        add("rviz/" + path, "share/rviz/" + path, cat)

    for repo, package, subtree in (
            ("rqt_robot_dashboard", "rqt_robot_dashboard", "images/"),
            ("qt_gui_core", "qt_gui", "resource/"),
            ("rqt", "rqt_gui", "resource/"),
            ("ros_control", "rqt_controller_manager", "resource/"),
            ):
        folder = "" if package == repo else package + "/"
        for path in inputs[repo]:
            if not path.startswith(folder + subtree) or not media(path):
                continue
            if package == "rqt_gui" and not path.endswith("/rqt.png"):
                continue
            category = "qt-graphic-package-review"
            add(repo + "/" + path, "share/" + package + "/" + path.removeprefix(folder), category)

    qrc = "octomap/octovis/src/icons.qrc"
    for entry in ET.parse(src / qrc).findall(".//file"):
        check(re.fullmatch(r"icons/[a-z-]+[.]png", entry.text), "unexpected Qt resource")
        key = "octomap/octovis/src/" + entry.text
        item = ident(src, key)
        embedded[item["sha256"]] = item
    check(len(embedded) == 21, "unexpected Oxygen inventory")
    check(sum(x["category"] == "font-ofl-1.1" for x in catalog.values()) == 4,
          "unexpected Liberation Sans inventory")
    body = ("\n\n".join(note) + "\n").encode()
    (target / "ASSET_NOTICE").write_bytes(body)
    review = {"schema": "noetic.assets.v1", "files": catalog, "embedded": embedded,
              "sourceCommits": {name: row["version"] for name, row in rows.items()},
              "noticeSHA256": s.sha(body), "lispNoticeSHA256": s.sha(lisp), "excludedFixtures": fixtures,
              "notices": rights, "resourceCollection": ident(src, qrc)}
    encoded = s.encode(review)
    (target / "assets.json").write_bytes(encoded)
    return s.sha(encoded)


def prepare(root, src, out):
    s.clean_destination(out)
    check(not out.is_relative_to(src), "review must be outside the source tree")
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".noetic-assets-") as temp:
        stage = Path(temp) / "review"
        digest = build_review(src, s.load(root), stage)
        check(digest == REVIEW_SHA256, "asset review differs from the approved catalog")
        s.clean_destination(out)
        stage.rename(out)
    print(json.dumps({"catalogSHA256": digest}))


def read_review(directory):
    path = directory / "assets.json"
    d = s.read_json(path)
    check(s.sha(path.read_bytes()) == REVIEW_SHA256, "unreviewed asset inventory")
    check(ident(directory, "ASSET_NOTICE")["sha256"] == d["noticeSHA256"], "asset notice changed")
    check(ident(directory, "LLGPL_NOTICE")["sha256"] == d["lispNoticeSHA256"], "Lisp notice changed")
    for item in d["notices"].values():
        sha = item["extractedSHA256"]
        check(ident(directory, "licenses/" + sha + ".txt")["sha256"] == sha, "upstream notice changed")
    return d


# The pinned MAVROS tree installs this launch name as a relative Git symlink.
APM_ALIAS = "share/mavros/launch/apm2.launch"
APM_DIGEST = "0faacd8e36c281e225cca1f467f19b673718be7fb5424ad591831160fcd6ac84"


def resource_consumer(prefix, file):
    rel = file.relative_to(prefix).as_posix()
    if rel == APM_ALIAS:
        check(file.parent.resolve() == file.parent and file.is_symlink()
              and os.readlink(file) == "apm.launch", "changed MAVROS launch link")
        check(s.load(HERE.parent)["mavros"]["version"] == "08142be72799b2685f89fde317756c1a9507e327",
              "unreviewed MAVROS source revision")
        original = file.with_name("apm.launch")
        check(not original.is_symlink() and original.is_file() and original.resolve() == original
              and original.stat().st_nlink == 1, "invalid MAVROS launch target")
        text = original.read_bytes()
        check(s.sha(text) == APM_DIGEST, "changed MAVROS launch content")
        return text
    check(not file.is_symlink() and file.resolve() == file and file.is_file(),
          "linked resource consumer: " + rel)
    return file.read_bytes()


def omit_examples(pkg):
    pkg = pkg.absolute()
    prefix = pkg / "opt/ros/noetic"
    check(pkg.name == "pkg" and pkg.resolve() == pkg and (pkg / "DEBIAN").is_dir()
          and prefix.resolve() == prefix, "use a disposable Debian staging directory")
    names = {Path(path).name.encode() for path in OMITTED}
    for rel, expected in OMITTED.items():
        file = prefix / rel
        check(file.resolve() == file and file.is_file() and file.stat().st_nlink == 1
              and s.sha(file.read_bytes()) == expected, "changed example or editor input")
    share = prefix / "share"
    check(share.resolve() == share and share.is_dir(), "linked resource directory")
    for file in share.rglob("*"):
        rel = file.relative_to(prefix).as_posix()
        if rel in OMITTED:
            continue
        if file.is_symlink() or rel == APM_ALIAS or (file.suffix.lower() in {
                ".launch", ".xml", ".rviz", ".xacro", ".urdf", ".test", ".yaml", ".yml", ".py", ".ui", ".qrc"
        } and file.is_file()):
            text = resource_consumer(prefix, file)
            check(not any(name in text for name in names), "reference to omitted example or editor source")
    # The desktop launch path is installed outside the share directory.
    objects = prefix / "lib/python3/dist-packages"
    for rel in ("qt_gui/about_handler.py", "rqt_gui/main.py"):
        data = objects / rel
        check(data.resolve() == data and data.is_file(), "missing desktop consumer")
        check(not any(name in data.read_bytes() for name in names), "desktop still references omitted media")
    for rel in OMITTED:
        (prefix / rel).unlink()


def selected(path):
    if path in OMITTED:
        return True
    return not path.startswith(EXCLUDED) and (
        path.startswith((EXTERNAL, FIXTURE)) or path in (FIXTURE.rstrip("/"), EXTERNAL.rstrip("/"), OCTOVIS)
        or media(path))


def prefix_files(prefix):
    check(prefix.is_dir() and prefix.resolve() == prefix, "linked or missing install prefix")
    for root, dirs, files in os.walk(prefix):
        p = Path(root)
        for name in list(dirs):
            folder = (p / name).relative_to(prefix).as_posix() + "/"
            if folder == EXCLUDED:
                dirs.remove(name)
            elif (p / name).is_symlink():
                check(not selected(folder) and not folder.startswith("share/"), "linked asset directory")
        for name in files:
            path = (p / name).relative_to(prefix).as_posix()
            if selected(path):
                f = p / name
                check(f.is_file() and not f.is_symlink() and f.stat().st_size < 64_000_000,
                      "linked or oversized asset")
                yield path, f.read_bytes()


def deb_files(deb):
    with subprocess.Popen(["dpkg-deb", "--fsys-tarfile", str(deb.resolve())],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            with tarfile.open(mode="r|", fileobj=proc.stdout) as tar:
                for entry in tar:
                    name = entry.name.removeprefix("./")
                    check(not name.startswith("/") and ".." not in PurePosixPath(name).parts, "unsafe package path")
                    if entry.isdir() or not name.startswith("opt/ros/noetic/"):
                        continue
                    path = name.removeprefix("opt/ros/noetic/")
                    check(PurePosixPath(path).as_posix() == path, "noncanonical package path")
                    if selected(path):
                        check(entry.isfile() and entry.size < 64_000_000, "linked or oversized package asset")
                        yield path, tar.extractfile(entry).read()
            check(proc.wait() == 0, "invalid Debian package")
        finally:
            if proc.poll() is None:
                proc.terminate()


def screen(d, contents):
    actual = {}
    external = {}
    fixtures = {}
    embedded = []
    for path, data in contents:
        check(path not in OMITTED, "unexpected example or editor source")
        check(path not in actual and path not in external and path not in fixtures, "duplicate asset file")
        check(not path.startswith(FIXTURE), "ROS Lisp XML-RPC test fixtures must not be packaged")
        check(not path.startswith(EXTERNAL), "External GeographicLib datasets must not be packaged")
        if path == OCTOVIS:
            check(not embedded, "duplicate viewer")
            positions = [m.start() for m in re.finditer(re.escape(MARK), data)]
            for digest, item in d["embedded"].items():
                check(any(s.sha(data[i:i+item["size"]]) == digest for i in positions),
                      "missing or modified embedded Oxygen icon")
                embedded.append(digest)
            check(len(positions) == len(embedded), "unreviewed embedded PNG")
            continue
        item = d["files"].get(path)
        check(item and s.sha(data) == item["sha256"], "unexpected or changed ROS asset")
        actual[path] = item["sha256"]
    check(len(set(SELECT) & actual.keys()) == 1, "expected one OGRE font definition")
    check(set(d["files"]) - set(SELECT) - OMITTED.keys() <= actual.keys(), "missing required ROS assets")
    check(not embedded or len(embedded) == 21, "Incomplete OctoVis resources")
    counts = Counter(d["files"][k]["category"] for k in actual)
    return {"scope": "candidate",
            "categories": dict(counts), "files": len(actual), "excludedDatasetFiles": len(external),
            "excludedFixtureFiles": len(fixtures), "embeddedIcons": len(embedded), "assetSetSHA256": s.sha(s.encode(actual)),
            "embeddedSetSHA256": s.sha(s.encode(sorted(embedded))), "reviewSHA256": REVIEW_SHA256,
            "ogreFont": next(iter(set(SELECT) & actual.keys()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--root", type=Path, default=HERE.parent)
    prep.add_argument("--src", type=Path)
    prep.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--review", type=Path, required=True)
    method = verify.add_mutually_exclusive_group(required=True)
    method.add_argument("--prefix", type=Path)
    method.add_argument("--deb", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        root = args.root.resolve(strict=True)
        prepare(root, args.src.absolute() if args.src else root / "src", args.output.absolute())
    else:
        d = read_review(args.review.absolute())
        result = screen(d, prefix_files(args.prefix.absolute()) if args.prefix else deb_files(args.deb))
        print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except s.Rejected as exc:
        raise SystemExit("Asset verification failed: " + str(exc))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError,
            ET.ParseError, tarfile.TarError, RuntimeError) as exc:
        raise SystemExit("Asset verification failed: " + type(exc).__name__)
