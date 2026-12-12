import io
import json
import os
import stat
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from reprobridge.bundle import detect, guard
from reprobridge.cli import main
from reprobridge.core import (
    Config,
    ReproError,
    read_snapshot,
    scan,
    trial,
    validate_names,
)
from reprobridge.inputs import read_case


class Cases(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.z = self.root / "case.zip"
        self.src = self.root / "src"
        self.src.mkdir()
        self.script = self.src / "main.py"
        self.script.write_text("raise ValueError('example')")

    def run_cli(self, *args):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            code = main(list(map(str, args)))
        return code, stream.getvalue()

    def test_zip_roundtrip(self):
        case = self.root / "case"
        code, log = self.run_cli(
            "capture", "--trust-local", "--project", self.src, "--out", case
        )
        self.assertEqual(code, 0, log)
        src = case / "reproduction.zip"
        with zipfile.ZipFile(src) as z:
            self.assertIsNone(z.testzip())
            self.assertIn("LICENSE", z.namelist())
        self.assertEqual(
            self.run_cli("export", src, "--trust-local", "--out", self.z)[0], 0
        )
        self.assertEqual(self.run_cli("verify", self.z, "--trust-local")[0], 0)
        self.assertEqual(self.run_cli("verify", self.z)[0], 1)

    def test_malformed(self):
        for data in (b"PK\x03\x04", b"invalid", b""):
            self.z.write_bytes(data)
            self.assertEqual(self.run_cli("verify", self.z, "--trust-local")[0], 1)

    def test_zip_members(self):
        link = zipfile.ZipInfo("project/link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for extra in (
            "project/../oops",
            "/tmp/oops",
            "project/aux.py",
            "project/main.py",
            "project/Main.py",
            "project/a\\b",
            "project/a:b",
            "other",
            link,
        ):
            with warnings.catch_warnings(), zipfile.ZipFile(self.z, "w") as z:
                warnings.simplefilter("ignore", UserWarning)
                z.writestr("project/main.py", "pass")
                # ZipInfo normalizes backslashes on Windows at construction time.
                # Deliberately write the original malicious name in the archive.
                if isinstance(extra, str):
                    entry = zipfile.ZipInfo(extra)
                    entry.filename = entry.orig_filename = extra
                else:
                    entry = extra
                z.writestr(entry, "bad")
            with self.assertRaisesRegex(ReproError, "path|entry"):
                read_case(self.z)

    def test_expansion(self):
        with zipfile.ZipFile(self.z, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("project/main.py", "X" * 5000)
        with (
            patch("reprobridge.inputs.LIMIT", 100),
            self.assertRaisesRegex(ReproError, "limits"),
        ):
            read_case(self.z)

    def test_conflicts(self):
        for paths in [
            ["foo", "foo/bar"],
            ["aa/x", "AA/y"],
            ["test.", "ok"],
            ["a/\u202ex"],
        ]:
            with self.assertRaises(ReproError):
                validate_names(paths)

    @unittest.skipUnless(os.name == "posix", "POSIX filesystem")
    def test_links(self):
        meta = self.root / "reprobridge.json"
        self.src.rename(self.root / "project")
        meta.symlink_to(self.root / "project/main.py")
        with self.assertRaises(ReproError):
            read_case(self.root)
        self.src.symlink_to(self.root / "project")
        with self.assertRaises(ReproError):
            read_snapshot(self.src)
        os.link(self.src / "main.py", self.src / "other")
        with self.assertRaises(ReproError):
            read_snapshot(self.root / "project")

    def test_manifest_cannot_override_policy(self):
        self.src.rename(self.root / "project")
        (self.root / "reprobridge.json").write_text(
            json.dumps({"config": {"engine": "local"}})
        )
        with patch("reprobridge.cli.trial") as run:
            self.assertEqual(self.run_cli("verify", self.root, "--trust-local")[0], 1)
            run.assert_not_called()

    def test_confidential(self):
        for value in (
            b"token=xy",
            b"DB_PASSWORD=hidden",
            b"x@site.example",
            b"\x00x",
            b"/home/example/app",
            b"Cookie: id=redacted",
            b"Authorization: Basic abcdefghi",
        ):
            self.assertTrue(scan({"x": value}), value)
            with self.assertRaises(ReproError):
                guard({"x": value}, False)
        name = "person@example.org"
        (self.src / name).write_text("text")
        code, output = self.run_cli("scan", "--project", self.src)
        self.assertEqual(code, 1)
        self.assertNotIn(name, output)

    def test_dynamic_diagnostic(self):
        self.script.write_text("raise ValueError('alice' + chr(64) + 'example.org')")
        out = self.root / "result"
        code, log = self.run_cli(
            "capture", "--project", self.src, "--out", out, "--trust-local"
        )
        self.assertEqual(code, 0, log)
        for name in ["report.html", "ISSUE.md", "reprobridge.json"]:
            self.assertNotIn(b"alice@example.org", (out / name).read_bytes())

    def test_remote_engine(self):
        with patch.dict(os.environ, DOCKER_HOST="tcp://example.invalid"):
            with self.assertRaisesRegex(ReproError, "local container"):
                trial(
                    {}, Config(["python"], ".", engine="docker", image="python"), None
                )

    def test_detection(self):
        self.assertEqual(
            detect({"requirements.txt": b"a==1", "main.py": b""}),
            (["Python"], ["a==1"], ["python", "main.py"]),
        )
        self.assertIn(
            "lib@2", detect({"package.json": b'{"dependencies":{"lib":"2"}}'})[1]
        )
