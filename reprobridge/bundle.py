"""Share only a checked snapshot and generated metadata."""

import json
import platform
import shutil
import tempfile
import zipfile
from pathlib import Path

from .core import ReproError, clean_env, run_process, scan
from .inputs import META_LIMIT
from .render import report
from .languages import languages, suggestions


def detect(files):
    langs = languages(files)
    pkg = json.loads(files.get("package.json", b"{}"))
    deps = []
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        deps.extend(f"{k}@{v}" for k, v in pkg.get(key, {}).items())
    deps.extend(
        x.strip()
        for x in files.get("requirements.txt", b"").decode().splitlines()
        if x.strip() and not x.startswith("#")
    )
    if "pyproject.toml" in files:
        try:
            import tomllib

            deps.extend(
                tomllib.loads(files["pyproject.toml"].decode())
                .get("project", {})
                .get("dependencies", [])
            )
        except ImportError:
            pass
    cmd = None
    if "tsconfig.json" in files:
        cmd = ["tsc", "--pretty", "false", "--noEmit"]
    elif "start" in pkg.get("scripts", {}):
        cmd = ["npm", "start"]
    else:
        for f in (
            "main.py",
            "app.py",
            "src/main.py",
            "index.js",
            "main.js",
            "src/main.js",
            "main.ts",
            "index.ts",
        ):
            if f in files:
                cmd = (
                    ["python", f]
                    if f.endswith(".py")
                    else ["tsc", "--noEmit", f]
                    if f.endswith(".ts")
                    else ["node", f]
                )
                break
    if cmd is None:
        candidates = suggestions(files)
        if len(candidates) == 1:
            cmd = candidates[0]
        elif candidates:
            main = [
                command
                for command in candidates
                if Path(command[-1]).stem.lower() == "main"
            ]
            if len(main) == 1:
                cmd = main[0]
    return langs, deps, cmd


def versions():
    info = {
        "host": platform.system() + " " + platform.machine(),
        "python": platform.python_version(),
    }
    with tempfile.TemporaryDirectory() as d:
        for name in ("node", "tsc", "npm"):
            exe = shutil.which(name)
            if exe:
                r = run_process(
                    [exe, "--version"], Path(d), clean_env(Path(d) / "home"), 4
                )
                if r.code == 0:
                    info[name] = r.output.strip()[:60]
    return info


def guard(files, allow):
    found = scan(files)
    names = scan({"paths": "\n".join(files).encode()})
    if (found or names) and not allow:
        details = []
        if not names:
            for hit in found[:3]:
                if not scan({"path": hit["file"].encode()}):
                    details.append(f"{ascii(hit['file'])} line {hit['line']}")
        where = " in " + ", ".join(details) if details else ""
        raise ReproError(
            "Blocked possible secrets: "
            + ", ".join(sorted({x["kind"] for x in found + names}))
            + where
            + ". Review with scan and omit private files using --exclude."
        )
    return found + names


def summary(m):
    s = m["stats"]
    return f"{s['input_files']} → {s['output_files']} files   ·   {s['input_bytes']:,} → {s['output_bytes']:,} bytes   ·   {s['candidate_trials']} trials"


REPLAY = """# Inspect before use. python -I verify.py --trust-local
import sys,json
from pathlib import Path
root=Path(__file__).resolve().parent
if sys.argv[1:]!=['--trust-local']:
    sys.exit('Review the entire bundle first. Explicit --trust-local required.')
sys.path.insert(0,str(root))
from _reprobridge_core import Config,read_snapshot,trial,snapshot_hash
meta=json.loads((root/'reprobridge.json').read_text(encoding='utf-8'))
c=Config(**meta['config'],engine='local',match='(?s).+')
snapshot=read_snapshot(root/'project')
if snapshot.skipped: sys.exit('Unexpected excluded files in bundle')
files=snapshot.files
if meta.get('project_sha256') and snapshot_hash(files)!=meta['project_sha256']:
    sys.exit('Project checksum mismatch')
for _ in range(2):
    r=trial(files,c,c.exit_code)
    if not r.accepted: sys.exit(r.reason)
print('Matched twice')
"""


def payload(m, files, allow):
    data = {"project/" + k: v for k, v in files.items()}
    data.update(report(m, files))
    data["reprobridge.json"] = json.dumps(m, indent=2, ensure_ascii=False).encode()
    if len(data["reprobridge.json"]) > META_LIMIT:
        raise ReproError("Manifest too large, reduce declared dependencies")
    guard(data, allow)
    data["LICENSE"] = Path(__file__).with_name("LICENSE").read_bytes()
    data["verify.py"] = REPLAY.encode()
    data["_reprobridge_core.py"] = Path(__file__).with_name("core.py").read_bytes()
    return data


def archive(path, data):
    with path.open("xb") as stream:
        try:
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
                for k, v in sorted(data.items()):
                    z.writestr(k, v)
        except BaseException:
            stream.close()
            path.unlink(missing_ok=True)
            raise
