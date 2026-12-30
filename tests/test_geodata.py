# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Local-only fixtures. No GeographicLib data or download is needed."""
import hashlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import geodata as geo


class Geodata(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.target = self.base / "destination"
        self.input = self.base / "input"
        self.input.mkdir()
        self.rows = {}
        for name in geo.inventory():
            file = self.input / name
            file.parent.mkdir(exist_ok=True)
            blob = ("synthetic " + name).encode()
            file.write_bytes(blob)
            self.rows[name] = {"size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}

    def make_archives(self, problem=None):
        for group, model in geo.MODELS.items():
            path = self.base / (model + ".tar.bz2")
            with tarfile.open(path, "w:bz2") as stream:
                for name in self.rows:
                    if name.startswith(group + "/"):
                        stream.add(self.input / name, arcname=name)
                if group == "geoids" and problem:
                    member = tarfile.TarInfo(problem)
                    if problem == "link":
                        member.type = tarfile.SYMTYPE
                        member.linkname = "other"
                    if problem == "too-big":
                        member.size = 200000
                    stream.addfile(member, io.BytesIO(bytes(member.size)))

    def test_source_install_and_readback(self):
        geo.install(self.target, self.rows, source=self.input)
        geo.tree(self.target, self.rows)
        for name in self.rows:
            self.assertEqual((self.target / name).read_bytes(), (self.input / name).read_bytes())

    def test_archive_install(self):
        self.make_archives()
        geo.install(self.target, self.rows, archive_dir=self.base)
        geo.tree(self.target, self.rows)

    def test_existing_directory_never_replaced(self):
        self.target.mkdir()
        with self.assertRaises(geo.Refused):
            geo.install(self.target, self.rows, source=self.input)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_destination_created_during_verification(self):
        old = geo.tree

        def race(*args, **kwargs):
            old(*args, **kwargs)
            self.target.mkdir(exist_ok=True)

        with patch.object(geo, "tree", side_effect=race), self.assertRaises(geo.Refused):
            geo.install(self.target, self.rows, source=self.input)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_digest_change_is_atomic(self):
        changed = self.input / "magnetic/emm2015.wmm.cof"
        changed.write_bytes(b"x" * changed.stat().st_size)
        with self.assertRaises(geo.Refused):
            geo.install(self.target, self.rows, source=self.input)
        self.assertEqual(list(self.base.iterdir()), [self.input])

    def test_nonsource_and_linked_data(self):
        entry = next(iter(self.rows))
        file = self.input / entry
        file.unlink()
        with self.assertRaises(geo.Refused):
            geo.tree(self.input, self.rows)
        file.symlink_to(self.input / "gravity/egm96.egm")
        with self.assertRaises(geo.Refused):
            geo.tree(self.input, self.rows)
        file.unlink()
        os.mkfifo(file)
        with self.assertRaises(geo.Refused):
            geo.tree(self.input, self.rows)

    def test_malformed_archive_no_partial_install(self):
        for bad in ("../outside", "/absolute", "link", "too-big", "geoids/egm96-5.pgm"):
            with self.subTest(path=bad):
                self.make_archives(bad)
                with self.assertRaises(geo.Refused):
                    geo.install(self.target, self.rows, archive_dir=self.base)
                self.assertFalse(self.target.exists())
                self.assertFalse((self.base / "outside").exists())

    def test_manifest_tamper(self):
        path = self.base / "changed.json"
        path.write_bytes(geo.MANIFEST.read_bytes() + b" ")
        with patch.object(geo, "MANIFEST", path), self.assertRaises(geo.Refused):
            geo.inventory()

    def test_package_gate_checks_paths_and_renamed_content(self):
        self.target.mkdir()
        (self.target / "other-file").write_bytes(b"unrelated")
        geo.check_staging(self.target, self.rows)
        with self.assertRaises(geo.Refused):
            geo.check_staging(self.input, self.rows)
        copied = self.target / "data.bin"
        copied.write_bytes((self.input / "gravity/egm96.egm").read_bytes())
        with self.assertRaises(geo.Refused):
            geo.check_staging(self.target, self.rows)
        copied.unlink()
        (self.target / "GeographicLib").symlink_to(self.input)
        with self.assertRaises(geo.Refused):
            geo.check_staging(self.target, self.rows)

    def test_directory_drift_and_external_symlinks(self):
        link = self.base / "linked"
        link.symlink_to(self.input)
        with self.assertRaises(geo.Refused):
            geo.install(self.target, self.rows, source=link)
        (self.input / "unreviewed").write_text("extra")
        with self.assertRaises(geo.Refused):
            geo.install(self.target, self.rows, source=self.input)


if __name__ == "__main__":
    unittest.main()
