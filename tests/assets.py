#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Exercise the media checks with the original, verified Noetic inputs."""
from pathlib import Path
import argparse
import importlib.util
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("noetic_assets", ROOT / "scripts/noetic-assets.py")
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)
SRC = ROOT / "src"
REVIEW = ROOT / "asset-review"


class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = a.read_review(REVIEW)
        cls.data = {key: (SRC / obj["source"]).read_bytes() for key, obj in cls.catalog["files"].items()}
        cls.viewer = b"".join((SRC / obj["source"]).read_bytes() for obj in cls.catalog["embedded"].values())
        cls.font = next(key for key, obj in cls.catalog["files"].items() if obj["category"] == "font-ofl-1.1")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.installed = {k: v for k, v in self.data.items() if k not in a.OMITTED}
        del self.installed[a.SELECT[1]]
        self.assertEqual(len(self.installed), 221)

    def test_install_and_font_versions(self):
        for definition in a.SELECT:
            files = {k: v for k, v in self.data.items() if k not in a.OMITTED and (k not in a.SELECT or k == definition)}
            result = a.screen(self.catalog, files.items())
            self.assertEqual(result["ogreFont"], definition)
            self.assertEqual(result["scope"], "candidate")
            self.assertEqual(result["categories"]["font-ofl-1.1"], 4)
            self.assertEqual(result["embeddedIcons"], 0)
            self.assertEqual(result["excludedDatasetFiles"], 0)
            self.assertEqual(result["excludedFixtureFiles"], 0)
        with self.assertRaises(a.s.Rejected):
            a.screen(self.catalog, self.data.items())
        del self.installed[a.SELECT[0]]
        with self.assertRaises(a.s.Rejected):
            a.screen(self.catalog, self.installed.items())

    def test_omitted_files_are_rejected(self):
        for path in a.OMITTED:
            self.assertTrue(a.selected(path))
            with self.assertRaises(a.s.Rejected):
                a.screen(self.catalog, [*self.installed.items(), (path, b"unexpected")])

    def test_oxygen(self):
        self.installed[a.OCTOVIS] = self.viewer
        self.assertEqual(a.screen(self.catalog, self.installed.items())["embeddedIcons"], 21)
        for bad in (b"", self.viewer[:-1], self.viewer + a.MARK):
            self.installed[a.OCTOVIS] = bad
            with self.assertRaises(a.s.Rejected):
                a.screen(self.catalog, self.installed.items())

    def test_missing_or_changed_assets(self):
        for name in (self.font, "share/rviz/" + a.OFL):
            damaged = self.installed.copy()
            del damaged[name]
            with self.assertRaises(a.s.Rejected):
                a.screen(self.catalog, damaged.items())
            damaged[name] = b"wrong"
            with self.assertRaises(a.s.Rejected):
                a.screen(self.catalog, damaged.items())
        with self.assertRaises(a.s.Rejected):
            a.screen(self.catalog, [*self.installed.items(), (self.font, self.installed[self.font])])

    def test_no_unreviewed_files_or_external_data(self):
        extra = ("share/other/unknown.mp3", "share/other/unknown.b64", "share/other/unknown.TTF",
                 "share/rviz/ogre_media/unlisted", a.FIXTURE + "test.b64", a.FIXTURE + "other.lisp",
                 a.EXTERNAL + "geoids/extra.pgm", a.EXTERNAL + "other.unknown")
        for path in extra:
            self.assertTrue(a.selected(path))
            with self.assertRaises(a.s.Rejected):
                a.screen(self.catalog, [*self.installed.items(), (path, b"extra")])
        self.assertFalse(a.selected(a.EXCLUDED + "other.ogg"))

    def test_stage_and_symlinks(self):
        stage = self.work / "stage"
        for path, content in self.installed.items():
            out = stage / path
            out.parent.mkdir(exist_ok=True, parents=True)
            out.write_bytes(content)
        self.assertEqual(a.screen(self.catalog, a.prefix_files(stage))["files"], 221)
        font = stage / self.font
        font.unlink()
        font.symlink_to(SRC / self.catalog["files"][self.font]["source"])
        with self.assertRaises(a.s.Rejected):
            a.screen(self.catalog, a.prefix_files(stage))
        font.unlink()
        font.write_bytes(self.installed[self.font])
        (stage / "share/unreviewed").symlink_to(self.work, target_is_directory=True)
        with self.assertRaises(a.s.Rejected):
            a.screen(self.catalog, a.prefix_files(stage))

    def test_locked_evidence(self):
        local = self.work / "review"
        shutil.copytree(REVIEW, local)
        a.read_review(local)
        for path in (local / "assets.json", local / "ASSET_NOTICE", local / "LLGPL_NOTICE",
                     next((local / "licenses").glob("*.txt"))):
            saved = path.read_bytes()
            path.write_bytes(saved + b" ")
            with self.assertRaises(a.s.Rejected):
                a.read_review(local)
            path.write_bytes(saved)
        self.assertEqual(len(self.catalog["excludedFixtures"]), 5)
        lisp = {path: obj for path, obj in self.catalog["notices"].items() if path.startswith("roslisp/")}
        self.assertEqual(len(lisp), 17)
        text = (local / "LLGPL_NOTICE").read_bytes()
        for path, obj in lisp.items():
            first, last = obj["lines"]
            data = b"".join((SRC / path).read_bytes().splitlines(keepends=True)[first - 1:last])
            self.assertEqual(a.s.sha(data), obj["extractedSHA256"])
            self.assertIn(data, text)
            self.assertIn(b"LLGPL", data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", type=Path, default=SRC)
    parser.add_argument("--review", type=Path, default=REVIEW)
    args = parser.parse_args()
    SRC, REVIEW = args.src.resolve(strict=True), args.review.resolve(strict=True)
    unittest.main(argv=["test_noetic_assets"], verbosity=2)
