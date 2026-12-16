"""Run the documented installer with a disposable home and no Git checkout."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pr_checks


ROOT = Path(__file__).resolve().parent


@unittest.skipUnless(os.name == "posix", "POSIX command installation")
class LocalInstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="trial home ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.target = self.home / ".local" / "bin" / "oss-triage"
        self.env = dict(os.environ, HOME=str(self.home),
                        PATH=str(Path(sys.executable).parent) + os.pathsep + os.defpath)

    def invoke(self, *cmd, expected=0):
        result = subprocess.run(cmd, env=self.env, cwd=self.home, capture_output=True,
                                text=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def install(self, *args, expected=0):
        return self.invoke(sys.executable, "-IB", ROOT / "install.py", *args, expected=expected)

    def test_default_copy_works_away_from_source(self):
        self.install()
        self.assertEqual(self.invoke(self.target, "--version").stdout.strip(),
                         "oss-triage " + pr_checks.VERSION)
        actual = self.invoke(self.target, "--demo", expected=2)
        original = self.invoke(sys.executable, "-IB", ROOT / "pr_checks.py", "--demo", expected=2)
        self.assertEqual(actual.stdout, original.stdout)
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_existing_command_is_preserved(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"my original")
        self.target.chmod(0o600)
        self.assertIn("already exists", self.install(expected=1).stderr)
        self.assertEqual(self.target.read_bytes(), b"my original")
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_dangling_symlink_is_preserved(self):
        self.target.parent.mkdir(parents=True)
        other = self.home / "other"
        self.target.symlink_to(other)
        self.assertIn("already exists", self.install(expected=1).stderr)
        self.assertTrue(self.target.is_symlink())
        self.assertFalse(other.exists())

    def test_legacy_command_in_custom_bin_dir(self):
        folder = self.home / "tools folder"
        self.install("--bin-dir", folder, "--legacy-name")
        target = folder / "oss-triage-checks"
        self.assertEqual(self.invoke(target, "--version").stdout.strip(),
                         "oss-triage-checks " + pr_checks.VERSION)
        self.assertFalse(self.target.exists())
