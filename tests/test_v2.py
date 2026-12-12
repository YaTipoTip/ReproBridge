import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reprobridge.core import pytest_diagnostic
from reprobridge.fixtures import unique


class Workflows(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "repro"
        self.src = self.root / "input"
        self.src.mkdir()
        (self.src / "main.py").write_text('unused = 123\nraise ValueError("example")\n')
        (self.src / "old.txt").write_text("removed-detail")

    def cli(self, *args, code=0):
        r = subprocess.run(
            [sys.executable, "-m", "reprobridge", *args, "--json"],
            capture_output=True,
            text=True,
            timeout=90,
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(r.returncode, code, r.stderr)
        return json.loads(r.stdout)

    def capture(self, *options, code=0):
        return self.cli(
            "capture",
            "--project",
            self.src,
            "--out",
            self.out,
            "--trust-local",
            *options,
            code=code,
        )

    def test_start_requires_trust(self):
        from reprobridge.workflows import guided_args
        from reprobridge.core import read_snapshot

        snap = read_snapshot(self.src)
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.print"):
            with patch("builtins.input", side_effect=["1", "", "local", "yes"]):
                self.assertIsNone(guided_args(self.src, snap))
            with patch("builtins.input", side_effect=["1", "", "local", "TRUST"]):
                args = guided_args(self.src, snap)
                self.assertIn("--command=python main.py", args)
                self.assertIn("--trust-local", args)

    def test_demo(self):
        data = self.cli("demo", "--out", self.out)
        self.assertEqual(data["stats"]["output_files"], 2)
        self.assertGreater(data["stats"]["reduction_passes"], 1)
        self.assertLess(data["stats"]["output_bytes"], data["stats"]["input_bytes"])
        self.assertEqual(
            json.loads((self.out / "project/basket.json").read_bytes())["items"], [{}]
        )
        self.assertEqual(
            self.cli("verify", self.out / "reproduction.zip", "--trust-local")[
                "passes"
            ],
            2,
        )
        self.assertEqual(self.cli("demo", "--out", self.out, code=2)["status"], "error")

    def test_diff_and_issue(self):
        data = self.capture(
            "--title", "</title><script>bad()</script>", "--expected", "Use EUR"
        )
        self.assertEqual(data["status"], "captured")
        self.assertEqual(
            self.cli("inspect", self.out / "reproduction.zip")["integrity"], "unchanged"
        )
        diff = self.cli("diff", self.out, "--project", self.src)
        self.assertEqual([x["change"] for x in diff], ["modified", "removed"])
        report = (self.out / "report.html").read_text(encoding="utf8")
        self.assertNotIn("removed-detail", report)
        self.assertNotIn("<script>bad()", report)
        self.assertIn("script-src 'sha256-", report)
        self.assertIn("Use EUR", (self.out / "ISSUE.md").read_text(encoding="utf8"))
        self.assertIn("unused", (self.src / "main.py").read_text())

    def test_plan_never_executes(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            from reprobridge.workflows import plan
            from argparse import Namespace

            with patch("builtins.print") as output:
                plan(Namespace(project=self.src, exclude=[], json=True))
                self.assertEqual(
                    json.loads(output.call_args.args[0])["command"],
                    ["python", "main.py"],
                )

    def test_changed_checksum_stops_before_execution(self):
        self.capture("--max-tests", "0")
        from reprobridge.cli import main

        (self.out / "project/main.py").write_text('raise ValueError("changed input")\n')
        self.assertEqual(self.cli("inspect", self.out, code=1)["integrity"], "changed")
        with (
            patch("reprobridge.cli.trial", side_effect=AssertionError) as run,
            patch("reprobridge.cli.log") as log,
        ):
            self.assertEqual(main(["verify", str(self.out), "--trust-local"]), 1)
            self.assertIn("content changed", str(log.call_args.args[0]))
            run.assert_not_called()

    def test_invalid_metadata(self):
        self.capture("--max-tests", "0")
        path = self.out / "reprobridge.json"
        m = json.loads(path.read_bytes())
        m["progress"] = [[1, 2, "x"]]
        path.write_text(json.dumps(m))
        self.assertIn("history", self.cli("inspect", self.out, code=2)["error"])

    def test_secret_in_issue(self):
        r = self.capture("--expected", "alice@example.org", code=2)
        self.assertNotIn("alice@", str(r))
        self.assertFalse(self.out.exists())

    def test_preserve_json(self):
        src = b'{"a":[1,2],"b":true}'
        (self.src / "fixed.json").write_bytes(src)
        self.capture("--keep", "fixed.json", "--shrink-json")
        self.assertEqual((self.out / "project/fixed.json").read_bytes(), src)
        with self.assertRaises(ValueError):
            unique([("a", 1), ("a", 2)])

    def test_wrong_node(self):
        s = "E   AssertionError\ntest_cart.py:1: AssertionError\nFAILED test_cart.py::other"
        self.assertFalse(
            pytest_diagnostic(s, "test_cart.py::test_sum", {"test_cart.py": b""})[0]
        )

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "install the pytest extra")
    def test_pytest_cart(self):
        node = "test_cart.py::test_quantity"
        data = self.cli(
            "capture",
            "--project",
            Path(__file__).resolve().parents[1] / "examples/pytest-cart",
            "--pytest",
            node,
            "--max-tests",
            "10",
            "--out",
            self.out,
            "--trust-local",
        )
        self.assertLess(data["stats"]["output_bytes"], data["stats"]["input_bytes"])
        self.assertIn(node, self.cli("inspect", self.out)["error"])
        self.assertEqual(self.cli("verify", self.out, "--trust-local")["passes"], 2)
