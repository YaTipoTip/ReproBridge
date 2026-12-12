import os
import sys
import tempfile
import unittest
from pathlib import Path

from reprobridge.core import Config, Reducer, ReproError, read_snapshot, scan, trial, signature, node_shim_argv
from unittest.mock import patch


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

    def test_crlf_error_oracle(self):
        files = {"run.py": b'import sys; sys.stdout.buffer.write(b"ORIGINAL_FAILURE: 42\\r\\n"); sys.exit(7)'}
        c = Config([sys.executable, "run.py"], r"ORIGINAL_FAILURE: 42$", engine="local")
        self.assertTrue(trial(files, c, 7).accepted)

    def test_file_uri_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp).resolve() / "space project"
            error = f"Error: example\n    at {p.as_uri()}/src/main.js:10:2"
            self.assertEqual(signature(error, p), "Error: example\nat file://<project>/src/main.js")

    def test_node_file_uri_temp_alias(self):
        # Simulate Node reporting a canonical/long Windows path instead of
        # the spelling of the temp directory that Python received.
        a = Path("/short/reprobridge-abcdefgh/project")
        b = Path("/short/reprobridge-ijklmnop/project")

        def error(root, name="main.js", message="example"):
            return (f"Error: {message}\n"
                    f"    at file:///C:/Long%20Temp/{root.parent.name}/project/src/{name}:10:2")

        self.assertEqual(signature(error(a), a), signature(error(b), b))
        self.assertNotEqual(signature(error(a), a), signature(error(b, "other.js"), b))
        self.assertNotEqual(signature(error(a), a), signature(error(b, message="changed"), b))
        unrelated = "Error: example\n    at file:///C:/external/project/src/main.js:10:2"
        self.assertNotEqual(signature(error(a), a), signature(unrelated, a))

    @unittest.skipUnless(os.name == "posix", "POSIX filesystem")
    def test_file_uri_resolved_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            actual = root / "real project"
            actual.mkdir()
            alias = root / "alias"
            alias.symlink_to(actual, target_is_directory=True)
            error = f"Error: example\n    at {actual.as_uri()}/src/main.js:10:2"
            self.assertEqual(signature(error, alias),
                             "Error: example\nat file://<project>/src/main.js")

    def test_node_shim_is_not_a_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shim = root / "tsc.cmd"
            script = root / "node_modules/typescript/bin/tsc"
            script.parent.mkdir(parents=True)
            script.touch()
            node = root / "node.exe"
            with patch("reprobridge.core.shutil.which", side_effect=[str(shim), str(node)]):
                self.assertEqual(node_shim_argv(["tsc", "a&b.ts"], {}),
                                 [str(node), str(script), "a&b.ts"])

    def test_invalid_regex(self):
        with self.assertRaises(ReproError):
            Config(["node", "x.js"], "[")


if __name__ == "__main__":
    unittest.main()
