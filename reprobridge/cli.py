"""Command entry point. Execution policy is always selected by the caller."""

import argparse
import json
import shlex
import shutil
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from . import __version__
from .bundle import archive, detect, guard, payload, summary, versions
from .core import (
    Config,
    Reducer,
    ReproError,
    digest,
    materialize,
    matches,
    read_snapshot,
    scan,
    snapshot_hash,
    trial,
)
from .inputs import read_case
from .workflows import (
    guided_args,
    demo_project,
    open_report,
    plan,
    pytest_argv,
    review,
    show,
)


def log(msg):
    msg = str(msg).replace("\033", "?")
    print(("\033[36m›\033[0m " if sys.stderr.isatty() else "> ") + msg, file=sys.stderr)


def policy(a):
    if a.trust_local:
        if a.engine:
            raise ReproError("Choose one execution mode")
        return "local"
    if not a.engine and sys.stdin.isatty() and not getattr(a, "json", False):
        try:
            if (
                input(
                    "Unrestricted host execution. Type TRUST for reviewed code only: "
                )
                == "TRUST"
            ):
                return "local"
        except EOFError:
            pass  # Non-interactive stdin must never grant implicit trust.
    if not a.engine or not a.image:
        raise ReproError(
            "Use --engine docker|podman --image IMAGE or --trust-local for reviewed projects"
        )
    return a.engine


def checked(files, c, count):
    for i in range(count):
        r = trial(files, c, c.exit_code)
        if not r.accepted:
            raise ReproError(
                f"Unstable or different failure on check {i + 1}: {r.reason}"
            )


def destination(path, root):
    dest = Path(path).absolute()
    if ".." in Path(path).parts:
        dest = dest.parent.resolve() / dest.name
    if dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(root):
        raise ReproError("Choose a new output outside the source")
    return dest


def capture(a, root, files, engine):
    out = destination(a.out or root.with_name(root.name + "-repro"), root)
    langs, deps, auto = detect(files)
    cmd = shlex.split(a.command) if a.command else auto
    if a.pytest:
        cmd = pytest_argv(a.pytest, files)
    if a.source and (a.files_only or not any(matches(p, a.source) for p in files)):
        raise ReproError(
            "Use --source with matching relative paths and without --files-only"
        )
    if a.files_only and a.shrink_json:
        raise ReproError("Use --files-only or --shrink-json separately")
    if a.preview and a.open:
        raise ReproError("Remove --open to preview without writing files")
    if any(len(v) > 500 or "\n" in v or "\r" in v for v in (a.title, a.expected)):
        raise ReproError("Use a single line up to 500 characters for each issue field")
    setup = shlex.split(a.setup) if a.setup else None
    if not cmd:
        raise ReproError("No entry point. Supply --command.")
    if any(Path(x).is_absolute() for x in cmd[1:] + (setup or [])[1:]):
        raise ReproError("Use relative arguments")
    if a.require_text is not None and not a.require_text.strip():
        raise ReproError("--require-text needs a nonblank marker")
    guard(
        {
            "argv": json.dumps([cmd, setup, deps]).encode(),
            "marker": (a.require_text or "").encode(),
            "issue": (a.title + "\n" + a.expected).encode(),
        },
        a.allow_secrets,
    )
    c = Config(
        cmd,
        a.match,
        setup,
        a.timeout,
        a.setup_timeout,
        a.exit_code,
        engine,
        a.image,
        require_text=a.require_text or "",
        pytest_node=cmd[-1] if a.pytest else "",
        compiler_locations=True,
    )
    log(
        f"{', '.join(langs)} · {len(deps)} dependencies · {engine} · {len(files)} files"
    )
    first = trial(files, c, c.exit_code)
    if not first.accepted:
        if first.code == 0 and trial(files, c, c.exit_code).accepted:
            raise ReproError("Unstable baseline: success followed by failure")
        raise ReproError("Baseline failed: " + first.reason)
    if not a.match_explicit and any(
        x in first.signature
        for x in (
            "Unknown option:",
            "unrecognized command-line option",
            "unknown argument:",
            "fatal error 100:",
            "No such file or directory",
            "ModuleNotFoundError:",
            "ERR_MODULE_NOT_FOUND",
            "Cannot find module",
            "can't open file",
            "ENOENT",
            "Missing script:",
            "error TS2307",
            "error TS6053",
            "error TS18003",
            "command not found",
        )
    ):
        raise ReproError(
            "Possible missing dependency or entry point. Check the tool, flags and environment, or explicitly target with --match."
        )
    c = replace(
        c, exit_code=first.code, fingerprint=digest(first.signature), sites=first.sites
    )
    checked(files, c, a.verify - 1)
    log(f"Baseline ×{a.verify} · exit {first.code} · {c.fingerprint[:12]}")
    reducer = Reducer(c, c.exit_code, a.max_tests, log)
    result = files
    rounds = 0
    while True:
        previous = result
        rounds += 1
        result = reducer.reduce(
            previous, a.keep, not a.files_only, a.shrink_json, tuple(a.source)
        )
        if (
            not a.until_stable
            or result == previous
            or not result
            or reducer.tests >= a.max_tests
        ):
            break
        log(f"Pass {rounds + 1} · revisiting earlier edits")
    if not result:
        raise ReproError("No project files required; check command")
    c = reducer.config
    checked(result, c, a.verify)
    if not c.sites and not c.require_text:
        log(
            "No project frames detected. Consider --require-text for a distinguishing marker."
        )
    stats = dict(
        reduction_passes=rounds,
        input_files=len(files),
        output_files=len(result),
        input_bytes=sum(map(len, files.values())),
        output_bytes=sum(map(len, result.values())),
        candidate_trials=reducer.tests,
        accepted_trials=reducer.accepted,
        candidate_budget=a.max_tests,
        protected_edits=reducer.protected_edits,
        baseline_passes=a.verify,
        final_passes=a.verify,
    )
    if reducer.rejections:
        log(
            "Rejected trials: "
            + ", ".join(
                f"{reason} ({count})"
                for reason, count in sorted(reducer.rejections.items())
            )
        )
    if a.max_tests and reducer.tests == a.max_tests:
        log("Candidate budget reached. Increase --max-tests to try more edits.")
    error = first.signature[:1600]
    if scan({"diagnostic": first.signature.encode()}):
        error = "[credential-like diagnostic omitted]"
    m = dict(
        version=__version__,
        title=a.title,
        expected=a.expected,
        project_sha256=snapshot_hash(result),
        progress=reducer.progress,
        before_sizes={k: len(files[k]) for k in result},
        languages=langs,
        dependencies=deps,
        host=versions(),
        execution=(engine + " " + a.image).strip(),
        stats=stats,
        rejections=reducer.rejections,
        error=error,
        findings=guard(result, a.allow_secrets),
        config=dict(
            command=cmd,
            setup=setup,
            timeout=a.timeout,
            setup_timeout=a.setup_timeout,
            exit_code=c.exit_code,
            fingerprint=c.fingerprint,
            sites=c.sites,
            compiler_locations=True,
            require_text=c.require_text,
        ),
    )
    if a.pytest:
        m["config"]["pytest_node"] = c.pytest_node
    data = payload(m, result, a.allow_secrets)
    if a.preview and not a.json:
        for k in sorted(data):
            print(k, len(data[k]))
        print(data["ISSUE.md"].decode())
    else:
        for k in sorted(result)[:25]:
            log(f"{k} · {len(result[k])} B")
    if not a.preview:
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as stage:
            tmp = Path(stage) / "bundle"
            materialize(data, tmp)
            archive(tmp / "reproduction.zip", data)
            tmp.rename(out)
        log(out)
    show(
        dict(
            status="preview" if a.preview else "captured",
            stats=stats,
            output=None if a.preview else str(out),
            files=sorted(data),
            command=cmd,
            fingerprint=c.fingerprint,
            sites=c.sites,
            rejections=reducer.rejections,
        ),
        summary(m)
        + (
            f"\nReport  {out / 'report.html'}\nShare   {out / 'reproduction.zip'}"
            if not a.preview
            else ""
        ),
        a.json,
    )
    if a.open:
        open_report(out / "report.html")


def bisect(a, files, engine):
    if engine != "local":
        raise ReproError("Offline dependency overlays require --trust-local")
    paths = [Path(x).resolve() for x in a.versions]
    if len(paths) < 2 or any(not x.is_dir() for x in paths):
        raise ReproError(
            "Provide at least two prepared version directories, oldest first"
        )
    c = Config(shlex.split(a.command), a.match, timeout=a.timeout, engine=engine)
    budget = a.max_checks

    def probe(i, ref=None):
        nonlocal budget
        if budget < 1:
            raise ReproError("Version budget exhausted; boundary unresolved")
        budget -= 1
        cfg = replace(c, overlay=str(paths[i]))
        runs = [trial(files, cfg, None) for _ in range(2)]
        if all(x.code == 0 and x.reason.startswith("command succeeded") for x in runs):
            log(paths[i].name + " clean")
            return None
        sig = (runs[0].code, runs[0].signature)
        if not all(x.accepted and (x.code, x.signature) == sig for x in runs) or (
            ref and sig != ref
        ):
            raise ReproError("Unstable or unrelated failure at " + paths[i].name)
        log(paths[i].name + " matched")
        return sig

    lo, hi = 0, len(paths) - 1
    if probe(lo):
        raise ReproError("Oldest must pass")
    target = probe(hi)
    if not target:
        raise ReproError("Newest must fail")
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if probe(mid, target):
            hi = mid
        else:
            lo = mid
    print("First failing candidate:", paths[hi].name, "after", paths[lo].name)


def main(argv_in=None):
    # Preserve the caller's encoding but avoid crashes on a legacy Windows console.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    p = argparse.ArgumentParser(
        prog="reprobridge", description="Reduce a repeatable failure in fresh copies."
    )
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="action", required=True)
    wizard = sub.add_parser("start", help="Pick a command or pytest test interactively")
    wizard.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    wizard.add_argument("--exclude", action="append", default=[])
    listing = sub.add_parser(
        "languages", help="List known extensions and suggested commands"
    )
    listing.add_argument("--json", action="store_true")
    wizard.add_argument(
        "--source",
        action="append",
        default=[],
        metavar="GLOB",
        help="Choose UTF-8 source files to shrink",
    )
    wizard.add_argument("--open", action="store_true")
    sub.add_parser("doctor", help="Host tools and isolation engines")
    sub.add_parser("demo", help="Reduce a built-in Python example, no project needed")
    for name in ("plan", "inspect", "diff"):
        x = sub.add_parser(
            name,
            help={
                "plan": "Preview detection without running code",
                "inspect": "Read bundle commands and files without execution",
                "diff": "Compare a case with your local source",
            }[name],
        )
        if name != "plan":
            x.add_argument("bundle", type=Path)
        if name != "inspect":
            x.add_argument("--project", type=Path, default=Path.cwd())
            x.add_argument("--exclude", action="append", default=[])
        if name == "diff":
            x.add_argument(
                "--patch", action="store_true", help="Print source hunks locally"
            )
        x.add_argument("--json", action="store_true")
    demo = sub.choices["demo"]
    demo.add_argument("--out")
    demo.add_argument("--open", action="store_true")
    demo.add_argument("--json", action="store_true")
    for name in ("capture", "reduce", "verify", "export", "bisect", "scan"):
        b = sub.add_parser(
            name,
            help={
                "capture": "Capture, minimize, verify and package",
                "reduce": "Run the same pipeline with a trial budget",
                "verify": "Replay a bundle directory or ZIP",
                "export": "Recheck and zip a bundle",
                "scan": "Inspect without execution",
                "bisect": "Find first failing offline dependency overlay",
            }[name],
        )
        if name in ("verify", "export"):
            b.add_argument("bundle", type=Path)
        else:
            b.add_argument("--project", type=Path, default=Path.cwd())
            b.add_argument("--exclude", action="append", default=[])
        if name in ("verify", "capture", "reduce", "export"):
            b.add_argument(
                "--json", action="store_true", help="One JSON result on stdout"
            )
        if name == "scan":
            continue
        b.add_argument("--engine", choices=["docker", "podman"])
        b.add_argument("--image", default="")
        b.add_argument(
            "--trust-local",
            action="store_true",
            help="Allow unrestricted host execution",
        )
        b.add_argument(
            "--allow-secrets",
            action="store_true",
            help="Accept possible disclosure in plaintext",
        )
        if name in ("capture", "reduce", "export"):
            b.add_argument("--out")
            b.add_argument(
                "--preview",
                action="store_true",
                help="Run checks and list export contents without writing files",
            )
        if name in ("verify", "export"):
            continue
        mode = b.add_mutually_exclusive_group(required=name == "bisect")
        mode.add_argument("--command", help='Quoted argv, for example "python app.py"')
        b.add_argument(
            "--match", help="Additional failure regex, use trusted expressions"
        )
        b.add_argument("--timeout", type=float, default=20)
        if name == "bisect":
            b.add_argument("--versions", nargs="+", required=True)
            b.add_argument("--max-checks", type=int, default=8)
            continue
        b.add_argument(
            "--require-text",
            help="Require literal output on capture and replay. Saved in the bundle. Never use secrets.",
        )
        mode.add_argument(
            "--pytest", metavar="FILE::TEST", help="Reduce a single failing pytest node"
        )
        b.add_argument(
            "--shrink-json",
            action="store_true",
            help="Try removing JSON fields and array items",
        )
        b.add_argument(
            "--open", action="store_true", help="Open the generated offline report"
        )
        b.add_argument(
            "--until-stable",
            action="store_true",
            help="Repeat reduction until a pass makes no changes or the shared budget runs out",
        )
        b.add_argument("--title", default="", help="Issue title")
        b.add_argument(
            "--expected", default="", help="Expected behaviour for the issue"
        )
        b.add_argument("--setup")
        b.add_argument("--setup-timeout", type=float, default=120)
        b.add_argument("--exit-code", type=int)
        b.add_argument(
            "--source",
            action="append",
            default=[],
            metavar="GLOB",
            help="Limit line reduction to matching UTF-8 files in any language. Repeat for multiple patterns.",
        )
        b.add_argument("--keep", action="append", default=[])
        b.add_argument("--verify", type=int, default=2)
        b.add_argument("--max-tests", type=int, default=60)
        b.add_argument("--files-only", action="store_true")
        b.add_argument("--reduce-lines", action="store_true", help=argparse.SUPPRESS)
    args = sys.argv[1:] if argv_in is None else argv_in
    if not args:
        p.print_help()
        print("\nFirst run: reprobridge demo --open\nYour code: reprobridge start .")
        return 0
    a = p.parse_args(args)
    try:
        if a.action == "languages":
            from .languages import GROUPS, TOOLS

            items = {
                name: {
                    "extensions": ["." + x for x in exts.split()],
                    "commands": {
                        ext: TOOLS[ext]
                        for ext in ("." + x for x in exts.split())
                        if ext in TOOLS
                    },
                }
                for name, exts in GROUPS.items()
            }
            rows = [
                f"{name:16} {', '.join(item['extensions']):26} {', '.join(dict.fromkeys(item['commands'].values()))}"
                for name, item in items.items()
            ]
            show(
                items,
                "Language         Extensions                 Suggested tool (requires installation)\n"
                + "\n".join(rows)
                + "\nOther languages: capture --command 'tool entry.ext' --source '*.ext'",
                a.json,
            )
            return 0
        if a.action == "start":
            snap = read_snapshot(a.project, a.exclude)
            root = a.project.resolve()
            options = guided_args(root, snap)
            if not options:
                print("Cancelled. No commands executed.")
                return 0
            selected = p.parse_args(options)
            selected.match_explicit = False
            selected.match = "(?s).+"
            selected.open = a.open
            selected.source = a.source
            capture(selected, root, snap.files, policy(selected))
            return 0
        if a.action == "demo":
            target = Path(a.out) if a.out else Path.cwd() / "reprobridge-demo"
            if not a.out:
                i = 1
                while target.exists() or target.is_symlink():
                    i += 1
                    target = Path.cwd() / f"reprobridge-demo-{i}"
            demo = p.parse_args(
                [
                    "capture",
                    "--command",
                    "python -I -S main.py",
                    "--match",
                    "KeyError: 'price'",
                    "--shrink-json",
                    "--until-stable",
                    "--max-tests",
                    "100",
                    "--title",
                    "Cart total fails when an item has no price",
                    "--expected",
                    "Identify the missing price before calculating the total.",
                    "--out",
                    str(target),
                ]
            )
            demo.open = a.open
            demo.json = a.json
            demo.match_explicit = True
            with tempfile.TemporaryDirectory() as temp:
                capture(demo, Path(temp).resolve(), demo_project(), "local")
            return 0
        if a.action == "plan":
            plan(a)
            return 0
        if a.action in ("inspect", "diff"):
            return review(a)
        if a.action == "doctor":
            print(
                json.dumps(
                    versions()
                    | {x: bool(shutil.which(x)) for x in ["docker", "podman"]},
                    indent=2,
                )
            )
            return 0
        if a.action in ("verify", "export"):
            files, m = read_case(a.bundle)
            root = a.bundle.resolve()
            guard(
                files | {"/manifest": json.dumps(m, ensure_ascii=False).encode()},
                a.allow_secrets,
            )
            c = Config(**m["config"], engine=policy(a), image=a.image, match="(?s).+")
            if not c.fingerprint or not isinstance(c.exit_code, int) or c.overlay:
                raise ReproError("Invalid fingerprint or configuration")
            if m.get("project_sha256") and snapshot_hash(files) != m["project_sha256"]:
                raise ReproError(
                    "Bundle content changed. Use inspect to review it, then recapture."
                )
            checked(files, c, 2)
            output = None
            if a.action == "export":
                m["execution"] = c.engine + " " + c.image
                m["host"] = versions()
                m["findings"] = guard(files, a.allow_secrets)
                m["stats"].update(
                    output_files=len(files),
                    output_bytes=sum(map(len, files.values())),
                    final_passes=2,
                )
                data = payload(m, files, a.allow_secrets)
                if not a.json:
                    for k in sorted(data):
                        print(k, len(data[k]))
                if not a.preview:
                    output = destination(
                        a.out or root.with_name(root.name + "-reviewed.zip"), root
                    )
                    archive(output, data)
            if a.json:
                print(
                    json.dumps(
                        dict(
                            status="verified",
                            passes=2,
                            output=str(output) if output else None,
                            files=sorted(files),
                        )
                    )
                )
            log("Verified twice")
            return 0
        root = a.project.resolve()
        snap = read_snapshot(a.project, a.exclude)
        if a.action == "scan":
            hits = []
            for path, content in snap.files.items():
                if len(hits) >= 100:
                    break
                label = "[sensitive path]" if scan({"name": path.encode()}) else path
                if label != path:
                    hits.append({"file": label, "kind": "sensitive path", "line": 1})
                hits.extend(scan({label: content})[: 100 - len(hits)])
            for h in hits:
                print(json.dumps(h))
            print(
                f"{len(snap.files)} files; {len(snap.skipped)} skipped; {len(hits)} findings"
            )
            return int(bool(hits))
        guard(snap.files, a.allow_secrets)
        engine = policy(a)
        a.match_explicit = a.match is not None
        if a.match is None:
            a.match = "(?s).+"
        if a.action == "bisect":
            if not 2 <= a.max_checks <= 100:
                raise ReproError("Use 2..100 checks")
            bisect(a, snap.files, engine)
        else:
            if not 0 <= a.max_tests <= 1000 or not 2 <= a.verify <= 10:
                raise ReproError("Use 0..1000 trials and 2..10 repetitions")
            capture(a, root, snap.files, engine)
        return 0
    except KeyboardInterrupt:
        log("Interrupted")
        return 130
    except (
        ReproError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
        RecursionError,
        EOFError,
    ) as e:
        log(
            e
            if isinstance(e, ReproError)
            else f"Invalid input or filesystem error ({type(e).__name__})"
        )
        if getattr(a, "json", False):
            print(
                json.dumps(
                    {
                        "status": "error",
                        "error": str(e)
                        if isinstance(e, ReproError)
                        else type(e).__name__,
                    }
                )
            )
        return 1 if a.action == "verify" else 2
