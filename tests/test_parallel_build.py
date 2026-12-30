# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Exercise the component handoff with local, synthetic, non-executable inputs."""
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/noetic-part.py"
spec = importlib.util.spec_from_file_location("noetic_part", SCRIPT)
part = importlib.util.module_from_spec(spec)
spec.loader.exec_module(part)
assets_spec = importlib.util.spec_from_file_location("assets", SCRIPT.with_name("noetic-assets.py"))
assets = importlib.util.module_from_spec(assets_spec)
assets_spec.loader.exec_module(assets)


class Parts(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.source = self.root / "source"
        self.lock = self.source / ".xgc2"
        self.lock.mkdir(parents=True)
        self.enterContext(patch.object(part, "ROOT", self.source))
        self.enterContext(patch.dict(os.environ, {
            "GITHUB_SHA": "a" * 40, "GITHUB_RUN_ID": "51", "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_REPOSITORY_ID": "99", "TARGET_ARCH": "amd64",
            "XGC2_DEB_VERSION": "1.2.3-4~noble", "GITHUB_OUTPUT": str(self.root / "producer"),
        }))
        context = {}
        for name, rel in part.recipe.CONTEXT.items():
            path = self.source / rel
            path.parent.mkdir(exist_ok=True)
            path.write_text(name)
            context[name] = part.recipe.digest(path.read_bytes())
        builder = {"schema": "noetic.local-builder.v1", "release": "24.04",
                   "image": part.recipe.SUITE, "index": "sha256:" + "1" * 64,
                   "linux": {"amd64": "sha256:" + "2" * 64, "arm64": "sha256:" + "3" * 64},
                   "context": context, "gazebo": "b" * 40}
        (self.lock / "builder.json").write_bytes(part.encode(builder))
        (self.lock / "build-inputs.json").write_bytes(part.encode({
            "builder": {"kind": "local-recipe", "sha256": part.sha(self.lock / "builder.json")}}))
        (self.lock / "product.yml").write_text("version: 1.2.3-4\n")
        inventories = {}
        for name in ("ros", "gazebo"):
            root = self.root / name
            doc = root / "doc"
            prefix = root / "prefix"
            (doc / name).mkdir(parents=True)
            (prefix / "bin").mkdir(parents=True)
            src = self.source if name == "ros" else self.source / "gazebo"
            for key in ("LICENSE", "NOTICE"):
                (src / key).write_text(name)
                (doc / key).write_text(name)
            (doc / name / "text").write_text(name)
            inventories[name] = part.notices.inventory(doc / name)
            (doc / "build-packages.tsv").write_text("tools")
            if name == "ros":
                (prefix / "setup.bash").touch()
                (prefix / "bin/link").symlink_to("../setup.bash")
                for key in ("ros-assets", "ros-declarations", "roslisp"):
                    (doc / key).mkdir()
                (doc / "copyright").touch()
            else:
                (doc / "runtime-assets.json").write_bytes(part.encode(
                    {"profile": "headless", "triplet": "x86_64-linux-gnu"}))
                (prefix / "bin/gzserver").touch(mode=0o755)
        (self.lock / "notices.json").write_bytes(part.encode(inventories))

    def test_mavros_launch_alias(self):
        prefix = self.root / "runtime"
        alias = prefix / assets.APM_ALIAS
        alias.parent.mkdir(parents=True)
        original = alias.with_name("apm.launch")
        sample = b"<launch/>"
        original.write_bytes(sample)
        alias.symlink_to("apm.launch")
        with self.assertRaises(assets.s.Rejected):
            assets.resource_consumer(prefix, alias)
        with patch.object(assets, "APM_DIGEST", assets.s.sha(sample)):
            self.assertEqual(assets.resource_consumer(prefix, alias), sample)
            extra = alias.with_name("extra.launch")
            extra.symlink_to("apm.launch")
            with self.assertRaises(assets.s.Rejected):
                assets.resource_consumer(prefix, extra)
            for target in ("./apm.launch", "../launch/apm.launch", "/apm.launch", "extra.launch", "missing"):
                alias.unlink()
                alias.symlink_to(target)
                with self.subTest(target=target), self.assertRaises(assets.s.Rejected):
                    assets.resource_consumer(prefix, alias)
            alias.unlink()
            alias.symlink_to("apm.launch")
            original.unlink()
            with self.assertRaises(assets.s.Rejected):
                assets.resource_consumer(prefix, alias)
            copy = alias.with_name("copy")
            copy.write_bytes(sample)
            original.symlink_to("copy")
            with self.assertRaises(assets.s.Rejected):
                assets.resource_consumer(prefix, alias)
            original.unlink()
            original.hardlink_to(copy)
            with self.assertRaises(assets.s.Rejected):
                assets.resource_consumer(prefix, alias)
            original.unlink()
            original.write_bytes(sample)
            launch = alias.parent
            launch.rename(launch.with_name("redirected"))
            launch.symlink_to("redirected")
            with self.assertRaises(assets.s.Rejected):
                assets.resource_consumer(prefix, alias)

    def test_launch_remains_a_screened_consumer(self):
        pkg = self.root / "pkg"
        (pkg / "DEBIAN").mkdir(parents=True)
        prefix = pkg / "opt/ros/noetic"
        alias = prefix / assets.APM_ALIAS
        alias.parent.mkdir(parents=True)
        alias.symlink_to("apm.launch")
        original = alias.with_name("apm.launch")
        image = prefix / "share/test/omitted.png"
        image.parent.mkdir()
        image.write_bytes(b"marker")
        original.write_bytes(b"<launch><!-- omitted.png --></launch>")
        with patch.object(assets, "APM_DIGEST", assets.s.sha(original.read_bytes())), patch.object(
                assets, "OMITTED", {"share/test/omitted.png": assets.s.sha(image.read_bytes())}):
            with self.assertRaisesRegex(assets.s.Rejected, "reference to omitted"):
                assets.omit_examples(pkg)
            self.assertTrue(image.is_file())

        # During a native build the verified MAVROS checkout is available.
        checkout = SCRIPT.parents[1] / "src"
        if checkout.is_dir():
            upstream = checkout / "mavros/mavros/launch"
            self.assertEqual(os.readlink(upstream / "apm2.launch"), "apm.launch")
            self.assertEqual(assets.s.sha((upstream / "apm.launch").read_bytes()), assets.APM_DIGEST)

    def test_source_and_attempt(self):
        first = part.identity("ros", "1")
        with self.assertRaises(ValueError):
            part.identity("ros", "2")
        os.environ["GITHUB_RUN_ATTEMPT"] = "2"
        self.assertEqual(first, part.identity("ros", "1"))
        self.assertNotEqual(first, part.identity("gazebo", "1"))
        for k, v in (("TARGET_ARCH", "arm64"), ("GITHUB_RUN_ID", "52"),
                     ("GITHUB_SHA", "2" * 40), ("XGC2_DEB_VERSION", "1.2.3-5~noble")):
            with patch.dict(os.environ, {k: v}):
                self.assertNotEqual(first, part.identity("ros", "1"))
        (self.source / "apt-host.txt").write_text("changed")
        with self.assertRaises(ValueError):
            part.identity("ros", "1")

    def test_isolated_reviews(self):
        for key in ("ros", "gazebo"):
            root = self.root / key
            part.review(root, key)
            (root / "doc" / key / "text").write_text("unexpected")
            with self.assertRaises(ValueError):
                part.review(root, key)

    def test_no_overlay_or_external_link(self):
        root = self.root / "ros"
        (root / "prefix/opt/gazebo").mkdir(parents=True)
        with self.assertRaises(ValueError):
            part.review(root, "ros")
        (root / "prefix/absolute").symlink_to(self.root / "source/LICENSE")
        with self.assertRaises(ValueError):
            part.write_tree(root, io.BytesIO())

    def test_preserve_runtime_and_notices(self):
        for name in ("ros", "gazebo"):
            payload = io.BytesIO()
            digests = part.write_tree(self.root / name, payload)
            dest = self.root / (name + "-out")
            dest.mkdir()
            payload.seek(0)
            self.assertEqual(digests, part.read_tree(dest, payload))
            part.review(dest, name)
            with self.assertRaises(ValueError):
                part.read_tree(dest, io.BytesIO(payload.getvalue()))

    def test_invalid_tar(self):
        for i, (name, typ, link) in enumerate((
                ("../other", tarfile.REGTYPE, ""), ("/tmp/outside", tarfile.REGTYPE, ""),
                ("prefix/../doc", tarfile.REGTYPE, ""), ("prefix//name", tarfile.REGTYPE, ""),
                ("prefix/path", tarfile.SYMTYPE, "/outside"), ("prefix/path", tarfile.SYMTYPE, "../doc"),
                ("prefix/path", tarfile.LNKTYPE, "doc"), ("prefix/path", tarfile.FIFOTYPE, ""),
                ("prefix/path", tarfile.CHRTYPE, ""), ("doc", tarfile.DIRTYPE, ""),
                ("unknown", tarfile.DIRTYPE, ""))):
            payload = io.BytesIO()
            with tarfile.open(mode="w", fileobj=payload) as tar:
                for key in ("prefix", "doc"):
                    entry = tarfile.TarInfo(key)
                    entry.type = tarfile.DIRTYPE
                    tar.addfile(entry)
                entry = tarfile.TarInfo(name)
                entry.type, entry.linkname = typ, link
                tar.addfile(entry)
            dest = self.root / str(i)
            dest.mkdir()
            payload.seek(0)
            with self.subTest(name=name, kind=typ), self.assertRaises((ValueError, OSError)):
                part.read_tree(dest, payload)

    def transport(self):
        # On the runner, outside the minimal compiler container.
        for name in ("ros", "gazebo"):
            src = self.root / name
            bundle = self.root / (name + "-transfer")
            dest = self.root / (name + "-unpacked")
            part.pack(name, src, bundle)
            record = (self.root / "producer").read_text().splitlines()[-1]
            self.assertTrue(record.startswith(name + "_amd64="))
            os.environ["XGC_" + name.upper() + "_RECEIPT"] = record.split("=", 1)[1]
            for key, value in (("GITHUB_RUN_ID", "52"), ("TARGET_ARCH", "arm64"),
                               ("GITHUB_SHA", "5" * 40), ("XGC2_DEB_VERSION", "1.2.3-5~noble")):
                with patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                    part.unpack(name, bundle, dest)
            with patch.dict(os.environ, {"GITHUB_RUN_ATTEMPT": "2"}):
                part.unpack(name, bundle, dest)
            part.review(dest, name)
            (bundle / part.ARCHIVE).write_bytes(b"changed")
            with self.assertRaises(ValueError):
                part.unpack(name, bundle, self.root / "invalid")
            (bundle / "manifest.json").write_bytes(b"{}")
            with self.assertRaises(ValueError):
                part.unpack(name, bundle, self.root / "invalid")
            self.assertFalse((self.root / "invalid").exists())


if __name__ == "__main__":
    if sys.argv[1:] == ["--transport"]:
        result = unittest.TextTestRunner().run(Parts("transport"))
        sys.exit(not result.wasSuccessful())
    unittest.main()
