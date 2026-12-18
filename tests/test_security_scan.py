import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
import contextlib
import io
import os
import subprocess
import tempfile

spec = importlib.util.spec_from_file_location("security_scan", Path(__file__).resolve().parents[1] / "scripts/security_scan.py")
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)


class SecurityScanTests(unittest.TestCase):
    def test_secrets_and_identity(self):
        samples = [b"gh" + b"p_" + b"a" * 36,
                   b"-----BEGIN " + b"OPENSSH PRIVATE KEY-----",
                   b'KUCOIN_API_SECRET="' + b"a1b2c3d4e5f6g7h8" + b'"',
                   b"KUCOIN_API_KEY=" + b"a1b2c3d4e5f6g7h8",
                   b"C:/" + b"Users/Someone/project",
                   b"https://name:" + b"private@example.org"]
        for sample in samples:
            with self.subTest(sample_type=samples.index(sample)):
                self.assertTrue(scan.findings(sample))

    def test_safe_examples(self):
        self.assertFalse(scan.findings(b'KUCOIN_API_SECRET=""\nPASSWORD="test-password"\nAPI_KEY="${API_KEY}"'))

    def test_paths(self):
        for path in (".env", ".env.production", "x/id_ed25519", "x/secrets.toml", "data/state.db", "x/datasets/raw.json", "output/trades_BTC_base.csv", "backup.bundle"):
            self.assertTrue(scan.forbidden(path), path)
        for path in (".env.example", "docs/report.md", "research/results.csv"):
            self.assertFalse(scan.forbidden(path), path)

    def test_index_cannot_be_hidden_by_working_copy_or_ignore(self):
        previous = Path.cwd()
        try:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                subprocess.run(["git", "init", "-q", str(root)], check=True)
                (root / ".gitignore").write_text(".env\n")
                (root / ".env").write_text("ignored")
                (root / "settings.py").write_bytes(b'API_KEY="' + b"a1b2c3d4e5f6g7h8" + b'"')
                subprocess.run(["git", "-C", str(root), "add", "-f", ".env", "settings.py"], check=True)
                (root / "settings.py").write_text("# clean working copy\n")
                output = io.StringIO()
                with patch.object(scan, "ROOT", root), patch("sys.argv", ["scanner", "--staged"]), contextlib.redirect_stdout(output):
                    self.assertEqual(scan.main(), 1)
                self.assertIn("forbidden-artifact", output.getvalue())
                self.assertIn("literal-credential-review", output.getvalue())
                self.assertNotIn("a1b2c3d4", output.getvalue())
                os.chdir(previous)
        finally:
            os.chdir(previous)

    def test_history_catches_deleted_private_file(self):
        previous = Path.cwd()
        try:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                subprocess.run(["git", "init", "-q", str(root)], check=True)
                (root / ".env").write_text("synthetic sample\n")
                subprocess.run(["git", "-C", str(root), "add", ".env"], check=True)
                command = ["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm"]
                subprocess.run(command + ["sample"], check=True)
                subprocess.run(["git", "-C", str(root), "rm", "-q", ".env"], check=True)
                subprocess.run(command + ["remove sample"], check=True)
                output = io.StringIO()
                with patch.object(scan, "ROOT", root), patch("sys.argv", ["scanner", "--history"]), contextlib.redirect_stdout(output):
                    self.assertEqual(scan.main(), 1)
                self.assertIn("forbidden-historical-artifact", output.getvalue())
                os.chdir(previous)
        finally:
            os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
