#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Offline source policy tests. Pass --mirror to exercise real shallow Git objects."""
from pathlib import Path
import argparse
import importlib.util
import json
import os
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("noetic_sources", ROOT / "scripts/noetic-sources.py")
sources = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sources)
MIRROR = None


class Inputs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve()
        self.rows = sources.load(ROOT)
        self.lock = json.loads((ROOT / ".xgc2/build-inputs.json").read_text())
        self.spec = (ROOT / "upstream.repos").read_bytes()
        (self.path / ".xgc2").mkdir()
        self.config = self.path / ".xgc2/build-inputs.json"
        self.config.write_bytes(sources.encode(self.lock))
        (self.path / "upstream.repos").write_bytes(self.spec)

    def test_source_only(self):
        self.lock["builder"] = None
        self.config.write_bytes(sources.encode(self.lock))
        self.assertEqual(len(sources.load(self.path)), 102)
        self.assertEqual(self.rows["angles"]["version"], "d2f5e3c0d09d52c28b982723f5d4d1b106babe94")

    def test_wrong_tag_resolution(self):
        self.lock["revisions"]["angles"] = "1" * 40
        self.config.write_bytes(sources.encode(self.lock))
        with self.assertRaises(sources.Rejected):
            sources.load(self.path)

    def test_new_location_rejected_even_with_updated_digest(self):
        altered = self.spec.replace(b"github.com/ros/", b"example.invalid/other/")
        (self.path / "upstream.repos").write_bytes(altered)
        self.lock["spec"] = sources.sha(altered)
        self.config.write_bytes(sources.encode(self.lock))
        with self.assertRaises(sources.Rejected):
            sources.load(self.path)

    def test_duplicate_and_symlinked_lock(self):
        data = self.config.read_bytes()
        self.config.write_bytes(b'{"schema":"other",' + data[1:])
        with self.assertRaises(sources.Rejected):
            sources.load(self.path)
        original = self.path / "other.json"
        original.write_bytes(data)
        self.config.unlink()
        self.config.symlink_to(original)
        with self.assertRaises(sources.Rejected):
            sources.load(self.path)

    def test_unknown_or_missing_license(self):
        for label in ("Unknown", "", "TODO", "NOASSERTION"):
            xml = f"<package><name>x</name><license>{label}</license></package>"
            with self.assertRaises(sources.Rejected):
                sources.metadata(xml.encode(), "product", "package.xml")
        with self.assertRaises(sources.Rejected):
            sources.record(self.path, "empty", self.rows["angles"], {}, self.path)
        self.assertTrue(sources.metadata(b"<package/>", "catkin", "test/mock_resources/package.xml")["fixture"])

    def test_no_implicit_network_or_collisions(self):
        dest = self.path / "out"
        with self.assertRaises(sources.Rejected):
            sources.fetch(dest, self.rows)
        with self.assertRaises(sources.Rejected):
            sources.fetch(dest, self.rows, self.path / "missing")
        dest.mkdir()
        keep = dest / "retain"
        keep.write_bytes(b"existing")
        with self.assertRaises(sources.Rejected):
            sources.fetch(dest, self.rows, self.path)
        self.assertEqual(keep.read_bytes(), b"existing")

    def test_explicit_transport_is_exact_and_nonrecursive(self):
        one = {"angles": self.rows["angles"]}
        calls = []

        def simulated(repo, *args, protocol=""):
            calls.append((args, protocol))
            if args[0] == "rev-parse":
                return one["angles"]["version"].encode()
            return b""

        with patch.object(sources, "git", simulated), patch.object(sources, "verify_checkout"):
            sources.fetch(self.path / "out", one, online=True)
        [(args, protocol)] = [item for item in calls if "fetch" in item[0]]
        self.assertEqual(protocol, "https")
        self.assertEqual(args[-2:], (one["angles"]["url"], one["angles"]["version"]))
        self.assertIn("--no-tags", args)
        self.assertIn("--no-recurse-submodules", args)

    def test_atomic_failure(self):
        dest = self.path / "failed"
        with patch.object(sources, "git", side_effect=sources.Rejected("interrupted")):
            with self.assertRaises(sources.Rejected):
                sources.fetch(dest, self.rows, self.path)
        self.assertFalse(dest.exists())
        self.assertFalse(list(self.path.glob(".noetic-import-*")))

    def test_real_mirror_and_tamper(self):
        if MIRROR is None:
            self.skipTest("pass --mirror for real object checks")
        selected = {name: self.rows[name] for name in ("angles", "geographic_info", "vrpn", "message_generation")}
        src = self.path / "src"
        sources.fetch(src, selected, MIRROR)
        self.assertEqual(len(sources.verify(src, selected)), 4)
        out = self.path / "notices"
        report = sources.licenses(src, selected, out)
        self.assertIn("message_generation", report["declarationOnly"])
        self.assertIn(b"Boost Software License", (out / "NOTICE").read_bytes())
        self.assertTrue(any(r["path"].endswith("angles.h") for r in report["sources"]["angles"]["notices"]))
        with self.assertRaises(sources.Rejected):
            sources.licenses(src, selected, self.path / "strict", require_full_text=True)
        with self.assertRaises(sources.Rejected):
            sources.licenses(src, selected, out)
        with self.assertRaises(sources.Rejected):
            sources.licenses(src, selected, src / "generated")
        for path in (src / "unexpected", src / "angles/extra", src / "vrpn/submodules/hidapi/unlocked"):
            path.write_bytes(b"invalid")
            with self.assertRaises(sources.Rejected):
                sources.verify(src, selected)
            path.unlink()
        header = src / "angles/angles/include/angles/angles.h"
        original = header.read_bytes()
        header.write_bytes(original + b"\n")
        with self.assertRaises(sources.Rejected):
            sources.verify(src, selected)
        header.write_bytes(original)
        wrong = {**selected, "angles": {**selected["angles"], "version": "0" * 40}}
        with self.assertRaises(sources.Rejected):
            sources.verify(src, wrong)
        wrong = {**selected, "angles": {**selected["angles"], "url": "https://example.invalid/other"}}
        with self.assertRaises(sources.Rejected):
            sources.verify(src, wrong)
        self.assertEqual(len(sources.verify(src, selected)), 4)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mirror", type=Path)
    MIRROR = parser.parse_args().mirror
    if MIRROR is not None:
        MIRROR = MIRROR.resolve(strict=True)
    unittest.main(argv=["test_noetic_sources"], verbosity=2)
