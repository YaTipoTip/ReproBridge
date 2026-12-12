import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from reprobridge.core import Config, ReproError, container_args, scan, trial


def cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "reprobridge", *map(str, args)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=45,
    )


class Release(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.src = self.d / "case"
        self.src.mkdir()
        self.out = self.d / "out"
        self.main = self.src / "main.py"
        self.main.write_text(
            'def unused():\n    return 4\nprint(2)\nraise ValueError("<script>alert(1)</script>")\n'
        )
        self.args = ["capture", "--project", self.src, "--out", self.out]

    def test_no_implicit_trust(self):
        self.assertIn("--trust-local", cli(*self.args).stderr)
        self.assertFalse(self.out.exists())
        with self.assertRaises(ReproError):
            trial({}, Config(["python"], "."), None)

    def test_container_policy(self):
        for engine in ("podman", "docker"):
            cfg = Config(
                ["python", "main.py"], ".", engine=engine, image="python:3.12-slim"
            )
            args = container_args(cfg, self.src, "case")
            self.assertTrue(args[args.index("-ec") + 1].startswith("exec 2>&1; "))
            for option in [
                "--network=none",
                "--pull=never",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--user=65534:65534",
                "--pids-limit=96",
                "--memory=768m",
                "--cpus=1",
            ]:
                self.assertIn(option, args)
            self.assertTrue(args[args.index("--mount") + 1].endswith(",readonly"))
            with (
                patch("reprobridge.core.shutil.which", return_value=None),
                self.assertRaises(ReproError),
            ):
                trial({}, cfg, None)

    def test_changed_error(self):
        c = Config([sys.executable, "main.py"], "Error", engine="local")
        from dataclasses import replace

        from reprobridge.core import digest

        r = trial({"main.py": b'raise TypeError("failure")'}, c, None)
        self.assertTrue(r.accepted)
        self.assertFalse(
            trial(
                {"main.py": b'raise ValueError("failure")'},
                replace(c, fingerprint=digest(r.signature)),
                1,
            ).accepted
        )

    def test_flaky_real_process(self):
        marker = self.d / "counter"
        self.main.write_text(
            f"from pathlib import Path\np=Path({str(marker)!r})\nx=p.exists()\np.touch()\nraise ValueError(str(x))"
        )
        # The controlled fixture embeds an absolute temporary path; it may
        # include a Windows user profile. Opt in for this test only.
        r = cli(*self.args, "--trust-local", "--allow-secrets")
        self.assertIn("Unstable", r.stderr)
        self.assertFalse(self.out.exists())

    def test_large_output(self):
        r = trial(
            {"m.py": b'print("x"*1100000);exit(1)'},
            Config([sys.executable, "m.py"], ".", engine="local"),
            None,
        )
        self.assertIn("1 MiB", r.reason)

    def test_secret_patterns(self):
        for value in [
            b"password=abcdef",
            b'api_key="example000"',
            b"Bearer " + b"Z" * 20,
            b"--token abcdefg",
        ]:
            self.assertTrue(scan({"p": value}))
        self.main.write_text('password="example000"\nraise Exception(password)')
        self.assertNotIn("example000", cli(*self.args, "--trust-local").stderr)
        self.assertFalse(self.out.exists())
        self.assertEqual(
            cli(*self.args, "--trust-local", "--allow-secrets").returncode, 0
        )
        self.assertNotEqual(cli("export", self.out, "--trust-local").returncode, 0)

    def test_invalid_parameters(self):
        for args in (
            ["--max-tests", "-1"],
            ["--timeout", "0"],
            ["--match", "["],
            ["--verify", "1"],
            ["--command", '"'],
        ):
            self.assertEqual(cli(*self.args, "--trust-local", *args).returncode, 2)
        self.assertEqual(
            cli(
                "capture",
                "--project",
                self.src,
                "--trust-local",
                "--out",
                self.src / "out",
            ).returncode,
            2,
        )

    def test_roundtrip(self):
        before = self.main.read_bytes()
        r = cli(*self.args, "--trust-local", "--preview")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.out.exists())
        r = cli(*self.args, "--trust-local")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(before, self.main.read_bytes())
        self.assertNotIn("unused", (self.out / "project/main.py").read_text())
        self.assertNotIn(
            "<script>", (self.out / "report.html").read_text(encoding="utf8")
        )
        z = self.d / "shared.zip"
        self.assertEqual(
            cli("export", self.out, "--out", z, "--trust-local").returncode, 0
        )
        with zipfile.ZipFile(z) as f:
            self.assertIsNone(f.testzip())
            f.extractall(self.d / "unpacked")
        self.assertEqual(
            cli("verify", self.d / "unpacked", "--trust-local").returncode, 0
        )
        self.assertNotEqual(
            subprocess.run(
                [sys.executable, "-I", str(self.out / "verify.py")], capture_output=True
            ).returncode,
            0,
        )

    def test_bisect(self):
        self.main.write_text(
            'import library\nif library.bad: raise ArithmeticError("version")'
        )
        paths = [self.d / str(i) for i in range(4)]
        for i, p in enumerate(paths):
            p.mkdir()
            (p / "library.py").write_text("bad=" + str(i >= 2))
        args = [
            "bisect",
            "--trust-local",
            "--project",
            self.src,
            "--command",
            "python main.py",
            "--versions",
            *paths,
        ]
        self.assertIn("2 after 1", cli(*args).stdout)
        self.assertIn("exhausted", cli(*args, "--max-checks", "2").stderr)
