"""Offline case reader. Only bundled JavaScript is allowed to run."""

import base64
import hashlib
import html
import json
from pathlib import Path


def esc(value):
    return html.escape(str(value))


def issue_text(m):
    cfg = m["config"]

    def block(s):
        return "\n".join("    " + line for line in s.splitlines())

    text = ""
    if m.get("expected"):
        text += "## Expected behaviour\n\n" + block(m["expected"]) + "\n\n"
    text += f"""## Observed behaviour

The command exits with code {cfg["exit_code"]}.

{block(m["error"])}

## How to reproduce

Extract the attached reproduction ZIP and review the code and commands.
Prepare the dependencies in an isolated environment. From the extracted
directory, run the following only if you trust the code.

    python -I verify.py --trust-local

The runner works on a temporary copy of project/.

"""
    for label, value in [
        ("Setup", cfg["setup"]),
        ("Command", cfg["command"]),
        ("Reduced locations", cfg.get("sites")),
        ("Required output", cfg.get("require_text")),
        ("Declared dependencies", m["dependencies"]),
        ("Host tools", m["host"]),
        ("Execution", m["execution"]),
    ]:
        if value:
            text += (
                f"{label}\n\n" + block(json.dumps(value, ensure_ascii=False)) + "\n\n"
            )
    return text


def sources(m, files, sites):
    # Preview a bounded amount of text even for a large snapshot.
    budget = 180000
    menu = []
    panels = []
    selected = {k for k, _ in sites}
    for i, name in enumerate(sorted(files, key=lambda k: (k not in selected, k))):
        if i >= 200:
            menu.append("<p>Showing 200 files. Use inspect for the full list.</p>")
            break
        raw = files[name]
        limit = min(64000, budget)
        snippet = raw[:limit].decode("utf8", "replace").splitlines()
        budget -= min(len(raw), limit)
        before = m.get("before_sizes", {}).get(name, len(raw))
        menu.append(
            f'<button data-file="f{i}" aria-pressed="{str(i == 0).lower()}">{esc(name)}<small>{before:,} → {len(raw):,} B</small></button>'
        )
        hits = {n for path, n in sites if path == name}
        rows = "".join(
            f'<span class="{"hit" if n in hits else "line"}"><i>{n}</i>{esc(line)}</span>'
            for n, line in enumerate(snippet[:800], 1)
        )
        if len(raw) > limit or len(snippet) > 800:
            rows += '<span class="notice">Preview truncated. See project/ for the complete file.</span>'
        panels.append(
            f'<section id="f{i}" class="file"><header>{esc(name)}<small>{len(raw):,} bytes</small></header><pre>{rows or "Empty file"}</pre></section>'
        )
    return "".join(menu), "".join(panels)


def chart(m):
    s = m["stats"]
    if not m.get("progress"):
        return "<p>No intermediate sizes recorded.</p>"
    points = (
        [(0, s["input_bytes"])]
        + [(i, b) for i, _, b in m["progress"]]
        + [(s["candidate_trials"], s["output_bytes"])]
    )
    trace = " ".join(
        f"H{800 * i / max(1, s['candidate_trials']):.2f} V{146 - 140 * b / max(1, s['input_bytes']):.2f}"
        for i, b in points
    )
    return f'<svg viewBox="0 0 800 154" role="img" aria-label="Bytes remaining after each accepted edit"><path fill="#dbf6ee" d="M0 6 {trace} V154 H0Z"/><path fill="none" stroke="#07856c" stroke-width="3" d="M0 6 {trace}"/></svg>'


def report(m, files):
    def resource(name):
        return Path(__file__).with_name(name).read_text(encoding="utf8")

    js = resource("report.js")
    digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    issue = issue_text(m)
    c = m["config"]
    s = m["stats"]
    sites = c.get("sites") or []
    menu, panels = sources(m, files, sites)
    title = m.get("title") or m["error"].split("\n")[0][:120] or "Captured failure"
    pct = 100 * (s["input_bytes"] - s["output_bytes"]) / max(1, s["input_bytes"])
    locations = "  ·  ".join(dict.fromkeys(f"{p}:{n}" for p, n in sites))
    rejected = "".join(
        f"<li>{esc(reason)} <b>{count}</b></li>"
        for reason, count in m.get("rejections", {}).items()
    )
    findings = "\n".join(
        f"{x['file']}:{x['line']} · {x['kind']}" for x in m["findings"]
    )
    details = "".join(
        f"<dt>{label}</dt><dd>{esc(json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)}</dd>"
        for label, v in [
            ("Command", c["command"]),
            ("Setup", c["setup"] or "None"),
            ("Execution", m["execution"]),
            ("Host", m["host"]),
            ("Declared dependencies", m["dependencies"] or "None detected"),
            ("Required output", c.get("require_text") or "None"),
            ("Diagnostic SHA-256", c["fingerprint"]),
            ("Project SHA-256", m.get("project_sha256", "Not recorded")),
        ]
    )
    body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'">
<title>{esc(title)} · ReproBridge</title><style>{resource("report.css")}</style></head>
<body><header class="top"><div><svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="9" fill="#162836"/><path stroke="#66efc4" stroke-width="3" fill="none" d="M7 23V10h10m8-1v13H15M6 16h20"/></svg>ReproBridge <small>v{esc(m["version"])}</small></div><strong>✓ &nbsp;{s["final_passes"]} final matches</strong></header>
<main><div class="kicker">{esc(" / ".join(m["languages"]) or "Custom command")} &nbsp; / &nbsp; EXIT {c["exit_code"]}</div>
<h1>{esc(title)}</h1><div class="error"><pre>{esc(m["error"])}</pre>{esc(locations)}</div>
<article><div>Files<b>{s["input_files"]:,} → {s["output_files"]:,}</b></div><div>Project bytes<b>{s["input_bytes"]:,} → {s["output_bytes"]:,}</b></div><div>Removed<b class="green">{pct:.1f}%</b></div><div>Edits accepted<b>{s["accepted_trials"]} of {s["candidate_trials"]}</b></div></article>
<nav>{"".join(f'<button data-tab="{i}" aria-pressed="{str(i == 0).lower()}">{name}</button>' for i, name in enumerate(["Source", "Reduction", "Replay", "GitHub issue"]))}</nav>
<section class="page"><div class="viewer"><aside><input type="search" placeholder="Filter files" aria-label="Filter files">{menu}</aside><div class="code">{panels}</div></div></section>
<section class="page card"><h2>Project size by trial</h2><header>{s["input_bytes"]:,} B <span>{s["output_bytes"]:,} B</span></header>{chart(m)}
<p>{s["candidate_trials"]} candidate runs · {s.get("reduction_passes", 1)} {"passes" if s.get("reduction_passes", 1) != 1 else "pass"} · {s["baseline_passes"]} baseline matches · {s["final_passes"]} final matches</p><h2>Rejected edits</h2><ul>{rejected or "<li>None recorded</li>"}</ul>{s.get("protected_edits", 0)} edits skipped to preserve tracked lines.</section>
<section class="page card"><h2>Replay the failure</h2><p>Review all files and commands in the extracted bundle. Install dependencies in an isolated environment. Only run trusted code locally.</p>
<pre>python -I verify.py --trust-local</pre><dl>{details}</dl><h2>Privacy review</h2><pre>{esc(findings or "No pattern matches. Check the files manually before sharing.")}</pre></section>
<section class="page card"><header><h2>Issue draft</h2><button id="copy">Copy Markdown</button></header><h3>{esc(title)}</h3><pre id="draft">{esc(issue)}</pre></section>
<footer>Generated locally by ReproBridge · Review the bundle before sharing.</footer></main><script type="text/javascript">{js}</script></body></html>"""
    return {"ISSUE.md": issue.encode(), "report.html": body.encode()}
