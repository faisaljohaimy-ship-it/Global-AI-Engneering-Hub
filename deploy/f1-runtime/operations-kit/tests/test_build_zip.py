"""Public ZIP acceptance: reproducibility, exact manifests and no live-state input."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
import zipfile

KIT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("f1_build_zip", KIT / "tools/build-zip.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class PackagingAcceptance(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="f1-package-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.package = self.root / "kit"
        shutil.copytree(KIT, self.package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    def test_identical_inputs_have_identical_zip_bytes_after_mtime_mode_changes(self):
        before = builder.assemble(self.package)
        for path in self.package.rglob("*"):
            if path.is_file():
                os.utime(path, (1000000000, 1000000000))
                path.chmod(0o600)
        after = builder.assemble(self.package)
        self.assertTrue(before == after, "ZIP bytes changed after metadata-only source changes")
        with zipfile.ZipFile(io.BytesIO(before[0])) as archive:
            self.assertTrue(all(item.date_time == (1980, 1, 1, 0, 0, 0) for item in archive.infolist()))
            self.assertTrue(all(item.compress_type == zipfile.ZIP_STORED for item in archive.infolist()))

    def test_manifest_covers_every_payload_and_hash_matches_exact_zip_bytes(self):
        zipped, manifest, metadata = builder.assemble(self.package)
        with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
            entries = {name.removeprefix(builder.NAME + "/"): archive.read(name) for name in archive.namelist()}
        described = {}
        for line in manifest.decode().splitlines():
            digest, path = line.split("  ", 1)
            described[path] = digest
        self.assertEqual(set(described), set(entries) - {"MANIFEST.sha256"})
        for path, digest in described.items():
            self.assertEqual(hashlib.sha256(entries[path]).hexdigest(), digest)
        self.assertEqual(entries["MANIFEST.sha256"], manifest)
        self.assertEqual(entries["PUBLICATION.json"], metadata)

    def test_unlisted_raw_state_logs_caches_and_unknown_files_are_never_packaged(self):
        before = builder.assemble(self.package)[0]
        forbidden = [".env", "runtime.db", "runtime.db-wal", "evidence/private-status.json",
                     "evidence/local-smoke/samples.jsonl", "tools/__pycache__/cached.pyc",
                     "tools/debug.tmp", "docs/unreviewed-host-results.json", "logs/runtime.log"]
        sentinel = "PRIVATE_SENTINEL_" + os.urandom(16).hex()
        for name in forbidden:
            path = self.package / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(sentinel)
        after = builder.assemble(self.package)[0]
        self.assertTrue(before == after, "Unlisted files changed the ZIP")
        self.assertFalse(sentinel.encode() in after, "Private bytes were packaged")

    def test_unsafe_or_duplicate_allowlist_entries_are_rejected(self):
        listing = self.package / builder.FILE_LIST
        original = listing.read_text()
        for entry in ("../secret.txt", "/tmp/private", "evidence/raw.json", "tools/runtime.db", "tools\\escape.py", "docs/tab\t.json"):
            listing.write_text(original + entry + "\n")
            with self.assertRaisesRegex(ValueError, "unsafe"):
                builder.assemble(self.package)
        listing.write_text(original + "README_EN.md\n")
        with self.assertRaisesRegex(ValueError, "duplicates"):
            builder.assemble(self.package)

    def test_listed_symlink_and_hardlink_are_refused_without_following_them(self):
        target = self.package / "README_EN.md"
        target.unlink()
        private = self.root / "private.txt"
        private.write_text("PRIVATE_SENTINEL")
        target.symlink_to(private)
        with self.assertRaisesRegex(ValueError, "symlink"):
            builder.assemble(self.package)
        target.unlink()
        os.link(private, target)
        with self.assertRaisesRegex(ValueError, "single-link"):
            builder.assemble(self.package)

    def test_runtime_pin_drift_is_refused(self):
        path = self.package / "reference/runtime-pins.json"
        pins = json.loads(path.read_text())
        pins["commit"] = "a" * 40
        path.write_text(json.dumps(pins))
        with self.assertRaisesRegex(ValueError, "runtime pin changed"):
            builder.assemble(self.package)

    def test_candidate_metadata_separates_synthetic_checkout_from_real_head(self):
        _, _, metadata = builder.assemble(self.package, kind="candidate", source_sha="a" * 40, pr_head="b" * 40)
        data = json.loads(metadata)
        self.assertEqual(data["publication"]["checkout_commit"], "a" * 40)
        self.assertEqual(data["publication"]["pull_request_head"], "b" * 40)
        self.assertEqual(data["runtime"]["commit"], builder.PIN)
        self.assertEqual(data["release_acceptance"], "NOT_EVALUATED")
        self.assertEqual(data["external_host_acceptance"], "NOT_EVALUATED")
        for arguments in (("candidate", "a" * 40, None), ("main", None, None), ("main", "main", None)):
            with self.assertRaises(ValueError):
                builder.publication_metadata(*arguments)

    def test_existing_or_source_output_directory_is_refused_and_preserved(self):
        output = self.root / "existing"
        output.mkdir()
        marker = output / "keep"
        marker.write_text("unchanged")
        with self.assertRaisesRegex(ValueError, "already exists"):
            builder.write_build(self.package, output)
        self.assertEqual(marker.read_text(), "unchanged")
        with self.assertRaisesRegex(ValueError, "outside"):
            builder.write_build(self.package, self.package / "out")

    def test_artifact_sidecars_match_the_zip_and_rebuild_is_identical(self):
        first = self.root / "first"
        second = self.root / "second"
        builder.write_build(self.package, first, kind="main", source_sha="c" * 40)
        builder.write_build(self.package, second, kind="main", source_sha="c" * 40)
        names = sorted(path.name for path in first.iterdir())
        self.assertEqual(names, sorted([builder.NAME + ".zip", builder.NAME + ".zip.sha256", "MANIFEST.sha256", "PUBLICATION.json"]))
        for name in names:
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())
        archive = (first / (builder.NAME + ".zip")).read_bytes()
        self.assertEqual((first / (builder.NAME + ".zip.sha256")).read_text(), hashlib.sha256(archive).hexdigest() + "  " + builder.NAME + ".zip\n")


if __name__ == "__main__":
    unittest.main()
