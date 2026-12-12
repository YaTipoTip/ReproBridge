"""Read-only project review, release checks and the installed sample."""

import difflib
import json
import sys
from pathlib import Path

from .bundle import detect, guard
from .core import MANIFESTS, Config, ReproError, read_snapshot, snapshot_hash
from .inputs import read_case
from .languages import suggestions


def demo_project():
    # No reads from the invoking directory or project-provided configuration.
    source = b"""import json

def invoice_label(record):
    return f"Invoice {record['id']}"

def total(lines):
    return sum(item["price"] for item in lines)

with open("basket.json", encoding="utf-8") as stream:
    basket = json.load(stream)
print(invoice_label(basket))
amount = total(basket["items"])
print(amount)
"""
    basket = {
        "id": "DEMO-027",
        "items": [{"price": n, "quantity": 1} for n in range(12)]
        + [{"cost": 19, "quantity": 2}],
        "currency": "EUR",
    }
    files = {"main.py": source, "basket.json": json.dumps(basket, indent=2).encode()}
    for i in range(6):
        files[f"receipts/{i}.json"] = json.dumps(
            {"id": i, "paid": True, "total": i * 25}
        ).encode()
    return files


def pytest_argv(node, files):
    path, sep, case = node.partition("::")
    path = path.replace("\\", "/").removeprefix("./")
    if (
        path not in files
        or not path.endswith(".py")
        or not sep
        or not case
        or path.startswith(("-", "@"))
        or "\n" in node
    ):
        raise ReproError(
            "Select one test in the snapshot, e.g. --pytest tests/test_cart.py::test_total"
        )
    return [
        "python",
        "-m",
        "pytest",
        "-q",
        "--tb=short",
        "--color=no",
        "--no-header",
        "-p",
        "no:cacheprovider",
        "--disable-warnings",
        path + "::" + case,
    ]


def show(data, human, as_json):
    print(json.dumps(data, ensure_ascii=True) if as_json else human)


def plan(a):
    snap = read_snapshot(a.project, a.exclude)
    guard(snap.files, False)
    langs, deps, cmd = detect(snap.files)
    tests = sorted(
        p
        for p in snap.files
        if Path(p).name.startswith("test_")
        and p.endswith(".py")
        or p.endswith("_test.py")
    )
    data = dict(
        files=len(snap.files),
        bytes=snap.size,
        skipped=len(snap.skipped),
        languages=langs,
        dependencies=deps,
        command=cmd,
        test_files=tests,
    )
    summary = [
        f"{snap.size:,} bytes in {len(snap.files)} files · {len(snap.skipped)} skipped",
        "Languages  " + (", ".join(langs) or "unknown"),
        "Command    " + (json.dumps(cmd) if cmd else "Choose --command or --pytest"),
        "Declared   " + (", ".join(deps[:10]) or "none detected"),
    ]
    if tests:
        summary.append("pytest     " + ", ".join(tests[:8]))
    summary.append(
        "No commands executed. Review the project before adding --trust-local."
    )
    show(data, "\n".join(summary), a.json)


def review(a):
    files, m = read_case(a.bundle)
    guard(files | {"/manifest": json.dumps(m, ensure_ascii=False).encode()}, False)
    cfg = Config(**m["config"], match=".")
    stamp = m.get("project_sha256")
    state = (
        ("unchanged" if snapshot_hash(files) == stamp else "changed")
        if stamp
        else "unrecorded"
    )
    if a.action == "inspect":
        data = dict(
            version=m["version"],
            integrity=state,
            files={k: len(v) for k, v in sorted(files.items())},
            command=cfg.command,
            setup=cfg.setup,
            sites=cfg.sites,
            exit_code=cfg.exit_code,
            fingerprint=cfg.fingerprint,
            require_text=cfg.require_text,
            error=m["error"],
            rejections=m.get("rejections", {}),
            stats=m["stats"],
        )
        lines = [
            f"ReproBridge {m['version']} · project checksum {state}",
            "Setup    " + json.dumps(cfg.setup),
            "Command  " + json.dumps(cfg.command),
            "Exit     " + str(cfg.exit_code),
            "Marker   " + json.dumps(cfg.require_text),
            "Expected " + json.dumps(m["error"]),
            *(f"{len(v):>8,} B  {k}" for k, v in sorted(files.items())),
            "Metadata only. No commands executed. A matching checksum does not establish trust.",
        ]
        show(data, "\n".join(lines), a.json)
        return int(state == "changed")
    original = read_snapshot(a.project, a.exclude).files
    guard(original, False)
    result = []
    for path in sorted(original.keys() | files.keys()):
        old = original.get(path)
        new = files.get(path)
        if old == new:
            continue
        kind = "removed" if new is None else "added" if old is None else "modified"
        result.append(
            dict(path=path, change=kind, before=len(old or b""), after=len(new or b""))
        )
        if a.json:
            continue
        print(f"{kind:>9}  {path}  {len(old or b'')} → {len(new or b'')} B")
        if a.patch and old is not None and new is not None:
            if max(len(old), len(new)) > 256 * 1024:
                print("  Text diff omitted above 256 KiB.")
                continue
            for line in difflib.unified_diff(
                old.decode().splitlines(),
                new.decode().splitlines(),
                fromfile="before/" + path,
                tofile="after/" + path,
                lineterm="",
            ):
                print(
                    "".join(
                        c if c.isprintable() or c == "\t" else repr(c)[1:-1]
                        for c in line
                    )
                )
    if a.json:
        print(json.dumps(result))
    return 0


def open_report(path):
    import webbrowser

    if not webbrowser.open(path.resolve().as_uri()):
        print("Open " + str(path.resolve()) + " in a browser.", file=sys.stderr)


def guided_args(project, snap):
    """Choose a target from the scanned snapshot without importing project code."""
    import re
    import shlex

    if not sys.stdin.isatty():
        raise ReproError("start needs a terminal. Use plan or capture for scripts.")
    guard(snap.files, False)
    langs, deps, cmd = detect(snap.files)
    print(
        f"{project} · {len(snap.files)} files · {snap.size:,} bytes · {len(snap.skipped)} skipped"
    )
    print(f"{', '.join(langs) or 'Custom command'} · {len(deps)} declared dependencies")
    options = []
    if cmd:
        options.append(("--command", shlex.join(cmd)))
    for path, data in sorted(snap.files.items()):
        if len(options) >= 15:
            break
        if not (Path(path).match("test_*.py") or path.endswith("_test.py")):
            continue
        for name in re.findall(
            rb"^(?:async +)?def +(test_\w+)\s*\(", data[:131072], re.M
        ):
            options.append(("--pytest", path + "::" + name.decode("ascii")))
            if len(options) >= 15:
                break
    for candidate in suggestions(snap.files):
        if len(options) >= 15:
            break
        if candidate != cmd:
            options.append(("--command", shlex.join(candidate)))
    for i, (mode, value) in enumerate(options, 1):
        print(f"  {i}. {mode[2:]}  {ascii(value)}")
    answer = input("Select a number or type a command (Enter cancels): ").strip()
    if not answer:
        return None
    if answer.isdecimal():
        if not 1 <= int(answer) <= len(options):
            raise ReproError("Choose a listed number.")
        mode, value = options[int(answer) - 1]
    else:
        mode, value = "--command", answer
    result = ["capture", mode + "=" + value, "--until-stable"]
    if any(
        path.endswith(".json") and Path(path).name not in MANIFESTS
        for path in snap.files
    ):
        if (
            input("Try removing JSON fields and array entries? [y/N] ").strip().lower()
            == "y"
        ):
            result.append("--shrink-json")
    title = input("Issue title (optional): ").strip()
    if title:
        result.append("--title=" + title)
    output = project.with_name(project.name + "-repro")
    i = 1
    while output.exists() or output.is_symlink():
        i += 1
        output = project.with_name(project.name + f"-repro-{i}")
    print(f"Output  {output}\nUp to 60 candidate runs plus baseline and final checks.")
    result.append("--out=" + str(output))
    engine = input("Choose docker, podman or local (Enter cancels): ").strip()
    if engine in ("docker", "podman"):
        image = input("Preloaded image name: ").strip()
        if not image or input("Run in this image? [y/N] ").strip().lower() != "y":
            return None
        result.extend(["--engine=" + engine, "--image=" + image])
    elif engine == "local":
        if (
            input(
                "Code can modify your files and use the network. Type TRUST to run locally: "
            )
            != "TRUST"
        ):
            return None
        result.append("--trust-local")
    else:
        return None
    return result
