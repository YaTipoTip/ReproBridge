"""Share only a checked snapshot and generated metadata."""

import html
import json
import platform
import shutil
import tempfile
import zipfile
from pathlib import Path

from .inputs import META_LIMIT
from .core import ReproError, clean_env, run_process, scan


def detect(files):
    langs = []
    for label, exts in [
        ("Python", (".py",)),
        ("JavaScript", (".js", ".cjs", ".mjs", ".jsx")),
        ("TypeScript", (".ts", ".tsx", ".mts", ".cts")),
    ]:
        if any(k.endswith(exts) for k in files):
            langs.append(label)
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
        raise ReproError(
            "Blocked possible secrets: "
            + ", ".join(sorted({x["kind"] for x in found + names}))
            + ". Review with scan, exclude, or explicitly --allow-secrets."
        )
    return found + names


def summary(m):
    s = m["stats"]
    return f"{s['input_files']} → {s['output_files']} files   ·   {s['input_bytes']:,} → {s['output_bytes']:,} bytes   ·   {s['candidate_trials']} trials"


def report(m, files):
    s = m["stats"]
    c = m["config"]
    how = "Review project/, reprobridge.json and verify.py. Install pinned dependencies in an isolated environment. From the extracted folder run python -I verify.py --trust-local ONLY for reviewed code, or use the installed reprobridge verify . --engine docker --image IMAGE with a prepared image."

    def block(value):
        return "\n".join("    " + line for line in value.splitlines())

    details = f"""Command argv: {json.dumps(c["command"])}
Setup argv: {json.dumps(c["setup"])}
Host tools: {json.dumps(m["host"])}
Execution: {m["execution"]}
Declared dependencies: {", ".join(m["dependencies"]) or "none detected"}
{summary(m)}
Baseline matches: {s["baseline_passes"]}. Final matches: {s["final_passes"]}.
Project locations (reduced): {json.dumps(c.get("sites"))}
Required output: {json.dumps(c.get("require_text") or None)}
Diagnostic SHA-256: {c["fingerprint"]}"""
    languages = " / ".join(
        x for x in ["Python", "JavaScript", "TypeScript"] if x in m["languages"]
    )
    issue = f"""## Reproduction · {languages or "custom command"}

Observed (exit {c["exit_code"]})

{block(m["error"])}

Expected behaviour: [describe the intended result]

### Steps

{how}

{block(details)}
"""
    e = html.escape
    tree = []
    prev = []
    for k in sorted(files):
        parts = k.split("/")
        for i, part in enumerate(parts):
            if prev[: i + 1] != parts[: i + 1]:
                tree.append(
                    "    " * i
                    + part
                    + ("/" if i < len(parts) - 1 else f"   {len(files[k])} B")
                )
        prev = parts
    findings = (
        "\n".join(f"{f['file']}:{f['line']} · {f['kind']}" for f in m["findings"])
        or "No pattern hits. Review all files manually."
    )
    rejected = (
        "\n".join(
            f"{count} × {reason}"
            for reason, count in sorted(m.get("rejections", {}).items())
        )
        or "No rejected trials recorded."
    )
    protected = s.get("protected_edits", 0)
    sites = c.get("sites")
    locations = (
        "\n".join(f"{path}:{line}" for path, line in sites)
        if sites
        else "No recorded project locations."
    )
    body = f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>ReproBridge • Case report</title>
<style>body{{background:#101920;color:#e7f3fa;font:16px/1.55 system-ui;margin:5vh auto;padding:0 5%;max-width:960px}}b,small{{color:#62e5be;letter-spacing:.13em}}h1{{font-size:clamp(24px,4vw,42px);line-height:1.2}}section,pre{{border-radius:14px;padding:20px;background:#1a2a35;overflow-wrap:anywhere;white-space:pre-wrap}}pre{{font-size:14px}}article{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,245px),1fr));gap:12px}}h2{{font-size:18px;margin-top:28px}}summary{{cursor:pointer;color:#62e5be}}details{{margin:25px 0}}</style>
<b>REPROBRIDGE / {e(str(m["version"]))}</b><h1>{e(" • ".join(m["languages"]))} failure</h1>
<article><section><small>FILES</small><br>{s["input_files"]} → {s["output_files"]}</section><section><small>BYTES</small><br>{s["input_bytes"]:,} → {s["output_bytes"]:,}</section><section><small>VERIFIED</small><br>{s["baseline_passes"]} baseline · {s["final_passes"]} final</section></article>
<h2>Diagnostic · exit {c["exit_code"]}</h2><pre>{e(m["error"])}</pre>
{s["accepted_trials"]} accepted / {s["candidate_trials"]} attempts · {e(m["execution"].strip())}
<h2>Source locations after reduction</h2><pre>{e(locations)}</pre>
<details><summary>Why edits were rejected</summary><pre>{e(rejected)}</pre>{protected} edits would remove a tracked line and were skipped without running the command.</details>
<h2>Remaining files</h2><pre>{e(chr(10).join(tree))}</pre><h2>Privacy review</h2><pre>{e(findings)}</pre><h2>Replay</h2>{e(how)}
<details open><summary>GitHub Issue · select and copy</summary><pre>{e(issue)}</pre></details></html>"""
    return {"ISSUE.md": issue.encode(), "report.html": body.encode()}


REPLAY = """# Inspect before use. python -I verify.py --trust-local
import sys,json
from pathlib import Path
root=Path(__file__).resolve().parent
if sys.argv[1:]!=['--trust-local']:
    sys.exit('Review the entire bundle first. Explicit --trust-local required.')
sys.path.insert(0,str(root))
from _reprobridge_core import Config,read_snapshot,trial
c=Config(**json.loads((root/'reprobridge.json').read_text(encoding='utf-8'))['config'],engine='local',match='(?s).+')
snapshot=read_snapshot(root/'project')
if snapshot.skipped: sys.exit('Unexpected excluded files in bundle')
files=snapshot.files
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
