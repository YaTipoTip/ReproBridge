"""Regenerate measured evidence from reviewed examples. Requires prepared tools."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

root = Path(__file__).resolve().parents[1]
reports = root / "reports"
cases = {
    "pandas-50980": (
        "pandas-dev/pandas/issues/50980",
        ["TypeError: Invalid comparison", "KeyError: 'A'"],
    ),
    "pyyaml-173": ("yaml/pyyaml/issues/173", ["AssertionError: PyYAML #173"]),
    "numpy-27985": (
        "numpy/numpy/issues/27985",
        ["AssertionError: arange returned [0]"],
    ),
    "python-bug": ("", ["ValueError: invalid invoice currency"]),
    "node-bug": ("", ["RB-DECIMAL-001"]),
    "ts-bug": ("", ["TS2322"]),
}


def hashes(path):
    return {
        p.relative_to(path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(path.rglob("*"))
        if p.is_file()
    }


def run(*args):
    result = subprocess.run(args, cwd=root, capture_output=True, text=True, timeout=150)
    if result.returncode:
        raise SystemExit(result.stderr or result.stdout or "Command failed")
    return (result.stdout + result.stderr).strip()


def measure(name, issue, markers):
    source = root / "examples" / name
    before = hashes(source)
    if issue:
        for pin in (source / "requirements.txt").read_text().splitlines():
            lib, want = pin.split("==")
            if version(lib) != want:
                raise SystemExit("Install " + pin)
    rb = [sys.executable, "-m", "reprobridge"]
    with tempfile.TemporaryDirectory() as t:
        out = Path(t) / name
        start = time.perf_counter()
        run(
            *rb,
            "capture",
            "--trust-local",
            "--project",
            source,
            "--out",
            out,
            "--max-tests",
            "40",
            "--verify",
            "3",
            "--match",
            markers[-1].replace("[", r"\[").replace("]", r"\]"),
        )
        elapsed = round(time.perf_counter() - start, 3)
        m = json.loads((out / "reprobridge.json").read_text(encoding="utf8"))
        if not all(x in m["error"] for x in markers):
            raise RuntimeError(m["error"])
        replay = run(*rb, "verify", out / "reproduction.zip", "--trust-local")
        standalone = run(sys.executable, "-I", out / "verify.py", "--trust-local")
        if before != hashes(source):
            raise RuntimeError("Changed source " + name)
        evidence = {
            "upstream": "https://github.com/" + issue if issue else None,
            "source": "examples/" + name,
            "original_sha256": before,
            "capture_seconds": elapsed,
            "zip_replay": replay,
            "standalone": standalone,
            "source_unchanged": True,
            "manifest": m,
        }
        (reports / (name + ".json")).write_text(json.dumps(evidence, indent=2) + "\n")
        shutil.copyfile(out / "report.html", reports / (name + ".html"))
        shutil.copyfile(out / "reproduction.zip", reports / (name + ".zip"))
        stats = m["stats"]
        print(
            name,
            stats["input_files"],
            stats["output_files"],
            stats["input_bytes"],
            stats["output_bytes"],
            elapsed,
            stats["candidate_trials"],
            flush=True,
        )


if __name__ == "__main__":
    reports.mkdir(exist_ok=True)
    for key, (issue, markers) in cases.items():
        measure(key, issue, markers)
