import os
import sys
import tempfile
import unittest
from pathlib import Path

from reprobridge.core import Config, Reducer, ReproError, read_snapshot, scan, trial


class CoreTests(unittest.TestCase):
    def config(self, **kwargs):
        return Config(
            [sys.executable, "run.py"], "ORIGINAL_FAILURE: 42", engine="local", **kwargs
        )

    def test_oracle_and_exit_code(self):
        files = {"run.py": b'print("ORIGINAL_FAILURE: 42"); raise SystemExit(7)'}
        self.assertTrue(trial(files, self.config(), None).accepted)
        self.assertTrue(trial(files, self.config(), 7).accepted)
        self.assertFalse(trial(files, self.config(), 1).accepted)
        self.assertFalse(
            trial({"run.py": b'raise Exception("other")'}, self.config(), 7).accepted
        )
        self.assertFalse(trial({}, self.config(), 7).accepted)

    def test_zero_exit_is_opt_in(self):
        files = {"run.py": b'print("ORIGINAL_FAILURE: 42")'}
        self.assertFalse(trial(files, self.config(), None).accepted)
        self.assertTrue(trial(files, self.config(), 0).accepted)

    def test_timeout_does_not_match(self):
        files = {
            "run.py": b'import time; print("ORIGINAL_FAILURE: 42", flush=True); time.sleep(5)'
        }
        result = trial(files, self.config(timeout=0.2), None)
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "reproduction timed out")

    def test_setup_and_fresh_workdir(self):
        files = {
            "run.py": b'from pathlib import Path\nassert Path("ready").read_text() == "yes"\nprint("ORIGINAL_FAILURE: 42"); raise SystemExit(7)'
        }
        setup = [
            sys.executable,
            "-c",
            'from pathlib import Path; Path("ready").write_text("yes")',
        ]
        for _ in range(2):
            self.assertTrue(trial(files, self.config(setup=setup), 7).accepted)
        self.assertFalse(trial(files, self.config(), 7).accepted)
        self.assertNotIn("ready", files)

    def test_env_stripped(self):
        os.environ["REPROBRIDGE_FAKE_PRIVATE_ENV"] = "do-not-pass"
        try:
            files = {
                "run.py": b'import os\nassert "REPROBRIDGE_FAKE_PRIVATE_ENV" not in os.environ\nprint("ORIGINAL_FAILURE: 42"); raise SystemExit(7)'
            }
            self.assertTrue(trial(files, self.config(), 7).accepted)
        finally:
            del os.environ["REPROBRIDGE_FAKE_PRIVATE_ENV"]

    def test_secret_scanner_reports_no_values(self):
        fake = b"ghp_" + b"X" * 32
        result = scan({"file.js": b'const x = "' + fake + b'";\n'})
        self.assertEqual(result[0]["kind"], "GitHub token")
        self.assertNotIn(fake.decode(), str(result))
        self.assertFalse(scan({"clean.js": b"const x = 2;"}))

    def test_snapshot_ignores_dependencies_and_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "main.js").write_text("main")
            (p / ".env").write_text("private")
            (p / "node_modules").mkdir()
            (p / "node_modules" / "thing").write_text("dependency")
            if os.name == "posix":
                (p / "link").symlink_to(p / ".env")
            self.assertEqual(set(read_snapshot(p).files), {"main.js"})

    def test_budget_and_keep(self):
        files = {
            "run.py": b'print("ORIGINAL_FAILURE: 42"); raise SystemExit(7)',
            "package.json": b"{}",
            "keep.txt": b"kept",
            "noise.js": b"not used",
        }
        reducer = Reducer(self.config(), 7, 8)
        result = reducer.reduce(files, ["keep.txt"], False)
        self.assertEqual(set(result), {"run.py", "package.json", "keep.txt"})
        self.assertLessEqual(reducer.tests, 8)
        self.assertEqual(Reducer(self.config(), 7, 0).reduce(files, [], False), files)

    def test_invalid_regex(self):
        with self.assertRaises(ReproError):
            Config(["node", "x.js"], "[")


if __name__ == "__main__":
    unittest.main()
