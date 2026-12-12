import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from reprobridge.bundle import detect, guard
from reprobridge.core import compiler_diagnostic, ReproError
from reprobridge.languages import suggestions


class LanguageTests(unittest.TestCase):
    def test_selection(self):
        files = {"game.pwn": b"", "pricing.inc": b""}
        self.assertEqual(detect(files), (["Pawn"], [], ["pawncc", "game.pwn"]))
        self.assertIsNone(detect(files | {"second.pwn": b""})[-1])
        self.assertFalse(suggestions({"-flag.c": b"", "@input.pwn": b""}))
        self.assertEqual(
            detect({"main.cpp": b""})[2], ["g++", "-fsyntax-only", "main.cpp"]
        )

    def test_project_frame(self):
        files = {"includes/tax.inc": b""}
        line = 'includes\\tax.inc(12) : error 017: undefined symbol "cost"'
        msg, sites = compiler_diagnostic(line, files)
        self.assertEqual(sites, (("includes/tax.inc", 12),))
        self.assertEqual(
            msg, compiler_diagnostic(line.replace("(12)", "(3)"), files)[0]
        )
        self.assertNotEqual(
            msg, compiler_diagnostic(line.replace("cost", "sum"), files)[0]
        )
        self.assertFalse(compiler_diagnostic(line, {})[0])

    def test_private_path_help(self):
        with self.assertRaises(ReproError) as e:
            guard({".vscode/tasks.json": b'\n"/home/private/build"'}, False)
        self.assertIn(".vscode/tasks.json", str(e.exception))
        self.assertIn("line 2", str(e.exception))
        self.assertNotIn("private/build", str(e.exception))

    def run_case(self, files, marker, *args):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            src = root / "src"
            src.mkdir()
            for name, data in files.items():
                (src / name).write_bytes(data)
            out = root / "case"
            cli = [sys.executable, "-m", "reprobridge"]

            def run(command):
                r = subprocess.run(command, capture_output=True, text=True, timeout=90)
                self.assertEqual(r.returncode, 0, r.stderr)

            run(
                [
                    *cli,
                    "capture",
                    "--project",
                    src,
                    "--out",
                    out,
                    "--trust-local",
                    "--until-stable",
                    "--match",
                    marker,
                    *args,
                ]
            )
            m = json.loads((out / "reprobridge.json").read_bytes())
            self.assertLess(m["stats"]["output_bytes"], m["stats"]["input_bytes"])
            self.assertEqual(files, {p.name: p.read_bytes() for p in src.iterdir()})
            run([*cli, "verify", out / "reproduction.zip", "--trust-local"])
            run([sys.executable, "-I", out / "verify.py", "--trust-local"])
            return m, {p.name: p.read_bytes() for p in (out / "project").iterdir()}

    def test_custom_text(self):
        m, result = self.run_case(
            {
                "data.odd": b"unrelated\nFAIL\nmore\n",
                "check.py": b"import sys\nif 'FAIL' in open('data.odd').read(): sys.exit('expected diagnostic')\n",
            },
            "expected diagnostic",
            "--command",
            "python check.py",
            "--source",
            "*.odd",
        )
        self.assertEqual(result["data.odd"], b"FAIL\n")
        self.assertIn(b"import sys", result["check.py"])

    @unittest.skipUnless(shutil.which("pawncc"), "needs pawncc")
    def test_pawn(self):
        path = Path(__file__).resolve().parents[1] / "examples/pawn-bug"
        m, result = self.run_case(
            {
                p.name: p.read_bytes()
                for p in path.glob("*")
                if p.suffix in (".pwn", ".inc")
            },
            "error 017",
        )
        self.assertIn("ShowTotal", m["error"])
        self.assertEqual(m["config"]["sites"][0][0], "main.pwn")
        self.assertNotIn("pricing.inc", result)

    @unittest.skipUnless(
        shutil.which("gcc") and sys.platform.startswith("linux"), "needs Linux GCC"
    )
    def test_gcc(self):
        m, result = self.run_case(
            {"main.c": b"int unused;\n#error CART_FAIL\n"}, "CART_FAIL"
        )
        self.assertEqual(m["config"]["sites"], [["main.c", 1]])

    @unittest.skipUnless(
        shutil.which("g++") and sys.platform.startswith("linux"), "needs Linux G++"
    )
    def test_cpp(self):
        m, result = self.run_case(
            {"main.cpp": b"int unused;\n#error CART_FAIL\n"}, "CART_FAIL"
        )
        self.assertEqual(m["config"]["sites"], [["main.cpp", 1]])

    @unittest.skipUnless(
        shutil.which("go") and sys.platform.startswith("linux"), "needs Linux Go"
    )
    def test_go(self):
        m, result = self.run_case(
            {"main.go": b"package main\nvar unused = 42\nvar cost = unknownValue\n"},
            "undefined: unknownValue",
        )
        self.assertEqual(m["config"]["sites"], [["main.go", 2]])

    @unittest.skipUnless(
        shutil.which("bash") and sys.platform.startswith("linux"), "needs Linux Bash"
    )
    def test_bash(self):
        self.run_case(
            {"main.bash": b"unused=1\necho CART_FAIL >&2\nexit 3\n"}, "CART_FAIL"
        )

    @unittest.skipUnless(
        shutil.which("perl") and sys.platform.startswith("linux"), "needs Linux Perl"
    )
    def test_perl(self):
        self.run_case({"main.pl": b'$unused=42;\ndie "CART_FAIL\\n";\n'}, "CART_FAIL")
