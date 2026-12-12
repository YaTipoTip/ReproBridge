import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from reprobridge.core import Config, ReproError, source_sites


class SourceIdentity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "case"
        self.src.mkdir()
        self.out = self.root / "result"
        self.trigger = self.src / "input.txt"
        self.trigger.write_text("trigger")
        self.code = self.src / "main.py"
        self.code.write_text(
            'import os\nif os.path.exists("input.txt"):\n'
            '    raise ValueError("invalid record")\nraise ValueError("invalid record")\n'
        )

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "reprobridge", *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def capture(self, *args):
        result = self.cli(
            "capture", "--project", self.src, "--out", self.out, "--trust-local", *args
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads((self.out / "reprobridge.json").read_text(encoding="utf8"))

    def test_identical_exceptions(self):
        case = self.capture()
        stats = case["stats"]
        self.assertGreater(stats["protected_edits"], 0)
        self.assertEqual(
            stats["candidate_trials"],
            stats["accepted_trials"] + sum(case["rejections"].values()),
        )
        self.assertIn("project source location changed", case["rejections"])
        self.assertIn(
            "main.py:3", (self.out / "report.html").read_text(encoding="utf8")
        )
        self.assertEqual(case["config"]["sites"], [["main.py", 3]])
        self.assertTrue((self.out / "project/input.txt").is_file())
        self.assertEqual((self.out / "project/main.py").read_text().count("raise"), 1)
        self.assertEqual(
            self.cli(
                "verify", self.out / "reproduction.zip", "--trust-local"
            ).returncode,
            0,
        )

    def restamp(self):
        # A recomputed checksum must still leave semantic checks in force.
        from reprobridge.core import snapshot_hash, read_snapshot

        path = self.out / "reprobridge.json"
        meta = json.loads(path.read_text(encoding="utf8"))
        meta["project_sha256"] = snapshot_hash(
            read_snapshot(self.out / "project").files
        )
        path.write_text(json.dumps(meta), encoding="utf8")

    def test_replay_rejects_branch_switch(self):
        self.capture("--max-tests", "0")
        (self.out / "project/input.txt").unlink()
        self.restamp()
        replay = self.cli("verify", self.out, "--trust-local")
        self.assertEqual(replay.returncode, 1)
        self.assertIn("location changed", replay.stderr)
        result = subprocess.run(
            [sys.executable, "-I", self.out / "verify.py", "--trust-local"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("location changed", result.stderr)

    def test_multiple_project_frames_move_independently(self):
        self.code.write_text(
            'def unused():\n    return 3\nfrom helper import boom\nprint("unused")\nboom()\n'
        )
        (self.src / "helper.py").write_text(
            'def discard():\n    return 0\ndef boom():\n    print("debug")\n    raise ValueError("boom")\n'
        )
        case = self.capture()
        self.assertEqual(case["config"]["sites"], [["main.py", 2], ["helper.py", 2]])
        self.assertEqual(self.cli("verify", self.out, "--trust-local").returncode, 0)

    def test_literal_marker_survives_export(self):
        self.code.write_text(
            'import os\nif os.path.exists("input.txt"): print("PATH[1]")\nraise ValueError("same")\n'
        )
        case = self.capture("--require-text", "PATH[1]")
        self.assertEqual(case["config"]["require_text"], "PATH[1]")
        self.assertEqual(
            self.cli(
                "export", self.out, "--trust-local", "--out", self.root / "out.zip"
            ).returncode,
            0,
        )
        (self.out / "project/input.txt").unlink()
        self.restamp()
        self.assertIn(
            "required text missing",
            self.cli("verify", self.out, "--trust-local").stderr,
        )

    def test_marker_guard(self):
        for value in ("  ", "password=examplevalue"):
            r = self.cli(
                "capture",
                "--project",
                self.src,
                "--trust-local",
                "--out",
                self.out,
                "--require-text",
                value,
            )
            self.assertEqual(r.returncode, 2)
            self.assertNotIn("examplevalue", r.stderr)
            self.assertFalse(self.out.exists())

    def test_project_paths(self):
        self.assertEqual(
            source_sites(
                "    at go (file://<project>/a%20b.js:13:4)\n"
                "    at /external/module.js:6:4\n"
                "src\\main.ts(9,4): error TS2322: invalid\n",
                {"a b.js": b"", "src/main.ts": b""},
            ),
            (("a b.js", 13), ("src/main.ts", 9)),
        )

    def test_invalid_locations(self):
        for value in ([["../bad", 1]], [["main.py", True]], [["a", 0]], "bad"):
            with self.assertRaises(ReproError):
                Config(["python"], ".", sites=value)

    def test_legacy_case(self):
        self.capture("--max-tests", "0")
        path = self.out / "reprobridge.json"
        m = json.loads(path.read_text(encoding="utf8"))
        m["version"] = "1.0.0"
        del m["config"]["require_text"], m["config"]["sites"]
        path.write_text(json.dumps(m))
        self.assertEqual(self.cli("verify", self.out, "--trust-local").returncode, 0)

    @unittest.skipUnless(shutil.which("node"), "Node unavailable")
    def test_javascript_branch_switch(self):
        self.code.unlink()
        (self.src / "main.js").write_text(
            'const fs = require("fs");\n'
            'if (fs.existsSync("input.txt")) throw new Error("same");\n'
            'throw new Error("same");\n'
        )
        m = self.capture()
        self.assertEqual(m["config"]["sites"], [["main.js", 2]])
        self.assertTrue((self.out / "project/input.txt").is_file())

    @unittest.skipUnless(shutil.which("tsc"), "tsc unavailable")
    def test_typescript_line_shift(self):
        self.code.unlink()
        (self.src / "main.ts").write_text(
            'const debug = 1;\nconst count: number = "x";\n'
        )
        (self.src / "tsconfig.json").write_text(
            '{"compilerOptions":{"skipLibCheck":true}}'
        )
        m = self.capture()
        self.assertEqual(m["config"]["sites"], [["main.ts", 1]])
