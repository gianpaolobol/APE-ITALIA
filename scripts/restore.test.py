"""Restore manifest preflight tests; no Docker daemon, real data, or restore."""
import hashlib
import os
import pathlib
import subprocess
import tempfile
import unittest

RESTORE = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "restore.sh"
STAMP = "20261129T013500Z"
DUMP = f"db-{STAMP}.dump"
EVIDENCE = f"evidence-{STAMP}.tar"
MANIFEST = f"SHA256SUMS-{STAMP}"


class RestorePreflight(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.backup = self.root / "backup"
        self.backup.mkdir()
        self.marker = self.root / "docker-called"
        docker = self.bin / "docker"
        docker.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$DOCKER_MARKER"\nexit 42\n')
        docker.chmod(0o700)
        # Stub the guard too: only the Docker config call is permitted in these tests.
        python = self.bin / "python3"
        python.write_text('#!/bin/sh\ncat >/dev/null\nexit 42\n')
        python.chmod(0o700)
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", DOCKER_MARKER=str(self.marker))
        (self.backup / DUMP).write_bytes(b"synthetic dump")
        (self.backup / EVIDENCE).write_bytes(b"synthetic archive")
        self.manifest = self.backup / MANIFEST
        self.manifest.write_text(self.record(DUMP) + self.record(EVIDENCE))

    def record(self, name):
        return f"{hashlib.sha256((self.backup / name).read_bytes()).hexdigest()}  {name}\n"

    def run_restore(self, stamp=STAMP, confirm="--yes"):
        return subprocess.run(["bash", str(RESTORE), str(self.backup), stamp, confirm], env=self.env, capture_output=True, text=True)

    def rejected(self, stamp=STAMP, confirm="--yes"):
        self.assertNotEqual(self.run_restore(stamp, confirm).returncode, 0)
        self.assertFalse(self.marker.exists(), "Docker was called before valid manifest")

    def test_valid_manifest_reaches_config_only(self):
        self.assertNotEqual(self.run_restore().returncode, 0)  # intentionally failing stub
        calls = self.marker.read_text().splitlines()
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].endswith("config --format json"))

    def test_missing_archive(self):
        (self.backup / EVIDENCE).unlink()
        self.rejected()

    def test_unrelated_manifest(self):
        (self.backup / "unrelated").write_bytes(b"ok")
        self.manifest.write_text(self.record("unrelated"))
        self.rejected()

    def test_duplicate_record(self):
        self.manifest.write_text(self.record(DUMP) * 2)
        self.rejected()

    def test_extra_record(self):
        self.manifest.write_text(self.manifest.read_text() + self.record(DUMP))
        self.rejected()

    def test_corruption(self):
        (self.backup / EVIDENCE).write_bytes(b"changed")
        self.rejected()

    def test_symlink(self):
        (self.backup / EVIDENCE).rename(self.backup / "elsewhere")
        (self.backup / EVIDENCE).symlink_to("elsewhere")
        self.rejected()

    def test_invalid_stamp(self):
        self.rejected("../bad")

    def test_no_confirmation(self):
        self.rejected(confirm="")

    def test_empty_dump(self):
        (self.backup / DUMP).write_bytes(b"")
        self.manifest.write_text(self.record(DUMP) + self.record(EVIDENCE))
        self.rejected()


if __name__ == "__main__":
    unittest.main()
