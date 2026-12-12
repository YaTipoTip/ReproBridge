import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "node-bug"
SIGNATURE = r"RB-DECIMAL-001: expected 12[.]50, received 12$"


def cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "reprobridge", *map(str, args)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


def hashes(root):
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


@unittest.skipUnless(shutil.which("node"), "Node.js not installed")
class IntegrationTests(unittest.TestCase):
    def test_node_capture_and_standalone_verifier(self):
        before = hashes(DEMO)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result"
            r = cli(
                "capture",
                "--trust-local",
                "--project",
                DEMO,
                "--out",
                out,
                "--command",
                "node src/main.js",
                "--match",
                SIGNATURE,
                "--reduce-lines",
                "--max-tests",
                "60",
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            manifest = json.loads((out / "reprobridge.json").read_text())
            stats = manifest["stats"]
            self.assertEqual(stats["input_files"], 20)
            self.assertEqual(stats["output_files"], 3)
            self.assertLess(stats["output_bytes"], stats["input_bytes"])
            self.assertEqual(stats["final_passes"], 2)
            self.assertEqual(cli("verify", out, "--trust-local").returncode, 0)
            standalone = subprocess.run(
                [sys.executable, str(out / "verify.py"), "--trust-local"],
                cwd=out,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(standalone.returncode, 0, standalone.stderr)
            # Breaking the reproducer must make verification fail.
            (out / "project" / "src" / "format.js").write_text(
                "export const formatTotal = n => n.toFixed(2);"
            )
            self.assertEqual(cli("verify", out, "--trust-local").returncode, 1)
        self.assertEqual(hashes(DEMO), before)

    def test_wrong_signature_and_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result"
            r = cli(
                "capture",
                "--trust-local",
                "--project",
                DEMO,
                "--out",
                out,
                "--command",
                "node src/main.js",
                "--match",
                "THIS_ERROR_DOES_NOT_EXIST",
            )
            self.assertEqual(r.returncode, 2)
            self.assertFalse(out.exists())
            out.mkdir()
            (out / "sentinel").write_text("preserve")
            r = cli(
                "capture",
                "--trust-local",
                "--project",
                DEMO,
                "--out",
                out,
                "--command",
                "node src/main.js",
                "--match",
                SIGNATURE,
            )
            self.assertEqual(r.returncode, 2)
            self.assertEqual((out / "sentinel").read_text(), "preserve")

    def test_capture_blocks_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            out = Path(tmp) / "out"
            shutil.copytree(DEMO, src)
            fake = "ghp_" + "Z" * 32
            (src / "private.js").write_text('const x = "' + fake + '";')
            r = cli(
                "capture",
                "--trust-local",
                "--project",
                src,
                "--out",
                out,
                "--command",
                "node src/main.js",
                "--match",
                SIGNATURE,
            )
            self.assertEqual(r.returncode, 2)
            self.assertFalse(out.exists())
            self.assertNotIn(fake, r.stderr + r.stdout)
            self.assertIn("GitHub token", r.stderr)


@unittest.skipUnless(shutil.which("tsc"), "TypeScript compiler not installed")
class TypeScriptTests(unittest.TestCase):
    def test_typescript_compile_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result"
            r = cli(
                "capture",
                "--trust-local",
                "--project",
                ROOT / "examples" / "ts-bug",
                "--out",
                out,
                "--command",
                "tsc --pretty false",
                "--match",
                r"TS2322: Type .* is not assignable to type",
                "--max-tests",
                "4",
                "--verify",
                "2",
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads((out / "reprobridge.json").read_text())["stats"]
            self.assertEqual(data["output_files"], 2)
            self.assertEqual(cli("verify", out, "--trust-local").returncode, 0)


if __name__ == "__main__":
    unittest.main()
