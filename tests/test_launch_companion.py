"""Offline checks for one-time, non-destructive local companion setup."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from experiments.launch_companion import check_host, host_url, prepare_material, REPO


class LaunchCompanionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "private"

    def test_creation_is_idempotent(self):
        fingerprint = prepare_material(self.root, "127.0.0.1")
        files = [self.root / name for name in ("pairing.token", "bridge.crt", "bridge.key")]
        original = [p.read_bytes() for p in files]
        self.assertEqual(len(fingerprint), 64)
        self.assertEqual(len(original[0].strip()), 64)
        self.assertEqual(prepare_material(self.root, "192.168.1.23"), fingerprint)
        self.assertEqual([p.read_bytes() for p in files], original)
        if os.name == "posix":
            self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
            for path in files:
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_incomplete_pair_is_not_replaced(self):
        self.root.mkdir(mode=0o700)
        key = self.root / "bridge.key"
        key.write_bytes(b"existing")
        key.chmod(0o600)
        with self.assertRaises(ValueError):
            prepare_material(self.root, "127.0.0.1")
        self.assertEqual(key.read_bytes(), b"existing")
        self.assertFalse((self.root / "bridge.crt").exists())
        self.assertFalse((self.root / "pairing.token").exists())

    def test_weak_token_rejected_before_creation(self):
        self.root.mkdir(mode=0o700)
        token = self.root / "pairing.token"
        token.write_text("short")
        token.chmod(0o600)
        with self.assertRaises(ValueError):
            prepare_material(self.root, "127.0.0.1")
        self.assertFalse((self.root / "bridge.crt").exists())
        self.assertEqual(token.read_text(), "short")

    @unittest.skipUnless(os.name == "posix", "uses POSIX symbolic links")
    def test_symlink_refused(self):
        self.root.mkdir(mode=0o700)
        external = Path(self.temp.name) / "external"
        external.write_text("unchanged")
        (self.root / "pairing.token").symlink_to(external)
        with self.assertRaises(ValueError):
            prepare_material(self.root, "127.0.0.1")
        self.assertEqual(external.read_text(), "unchanged")

    def test_only_local_address(self):
        for host in ("0.0.0.0", "::", "8.8.8.8", "192.0.2.1", "224.0.0.1", "169.254.1.2"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                check_host(host)
        for host in ("127.0.0.1", "::1", "10.1.2.3", "172.16.1.2", "192.168.1.23", "fd00::1"):
            with self.subTest(host=host):
                self.assertEqual(check_host(host), host)
        self.assertEqual(host_url("fd00::1", 8643), "https://[fd00::1]:8643")

    def test_dry_run_never_writes(self):
        result = subprocess.run(
            [sys.executable, str(REPO / "experiments" / "launch_companion.py"),
             "--root", str(self.root), "--host", "192.168.1.23", "--dry-run"],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("https://192.168.1.23:8643", result.stdout)
        self.assertFalse(self.root.exists())

    @unittest.skipUnless(os.name == "posix", "uses POSIX permissions")
    def test_insecure_root_refused(self):
        self.root.mkdir(mode=0o755)
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            prepare_material(self.root, "127.0.0.1")
        self.assertFalse((self.root / "pairing.token").exists())
