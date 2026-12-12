"""Deterministic file/line minimization with a user-supplied failure oracle."""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import unicodedata
import uuid
from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import unquote

# No network or OS-level sandbox is implied by a temporary directory.
IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".cache",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".hypothesis",
    ".next",
    ".nuxt",
    "coverage",
    ".turbo",
    ".parcel-cache",
    "__pycache__",
    ".venv",
    ".idea",
    "venv",
    ".tox",
    ".ssh",
    ".aws",
    ".kube",
    ".docker",
    ".config",
    ".gnupg",
}
IGNORE_NAMES = {
    ".npmrc",
    ".git-credentials",
    ".git",
    ".htpasswd",
    "id_dsa",
    "id_ecdsa",
    ".netrc",
    ".pypirc",
    ".ds_store",
    "credentials.json",
    "service-account.json",
    "id_rsa",
    "id_ed25519",
}
IGNORE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore"}
MANIFESTS = {
    "pyproject.toml",
    "requirements.txt",
    "uv.lock",
    "poetry.lock",
    "Pipfile",
    "Pipfile.lock",
    "package.json",
    "package-lock.json",
    "npm-shrinkwrap.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lock",
    "bun.lockb",
    "tsconfig.json",
    "jsconfig.json",
}
MAX_OUTPUT = 1024 * 1024
MAX_FILES = 10000
MAX_BYTES = 100 * 1024 * 1024


class ReproError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    command: list[str]
    match: str
    setup: list[str] | None = None
    timeout: float = 20.0
    setup_timeout: float = 120.0
    exit_code: int | None = None

    engine: str = ""
    image: str = ""
    fingerprint: str = ""
    overlay: str = ""
    # None preserves replay compatibility with bundles captured before 1.0.1.
    sites: tuple[tuple[str, int], ...] | None = None
    require_text: str = ""
    pytest_node: str = ""
    compiler_locations: bool = False

    def __post_init__(self):
        if type(self.compiler_locations) is not bool:
            raise ReproError("Invalid compiler location option")
        if not isinstance(self.pytest_node, str) or len(self.pytest_node) > 1024:
            raise ReproError("Invalid pytest node")
        if not isinstance(self.require_text, str) or len(self.require_text) > 512:
            raise ReproError("Expected a literal marker of at most 512 characters")
        if self.sites is not None:
            if not isinstance(self.sites, (list, tuple)) or len(self.sites) > 2048:
                raise ReproError("Invalid or excessive source locations")
            for pair in self.sites:
                if (
                    not isinstance(pair, (tuple, list))
                    or len(pair) != 2
                    or not isinstance(pair[0], str)
                    or type(pair[1]) is not int
                    or not 1 <= pair[1] <= MAX_BYTES + 1
                ):
                    raise ReproError("Invalid source location")
                safe_path(pair[0])
            object.__setattr__(self, "sites", tuple(map(tuple, self.sites)))
        if (
            not isinstance(self.command, list)
            or not self.command
            or not all(isinstance(x, str) for x in self.command)
        ):
            raise ReproError("A non-empty command argv is required.")
        if self.setup is not None and (
            not isinstance(self.setup, list)
            or not self.setup
            or not all(isinstance(x, str) for x in self.setup)
        ):
            raise ReproError("Setup must be a non-empty command argv.")
        if any(
            not arg or "\0" in arg for arg in (self.command[0], *(self.setup or [])[:1])
        ):
            raise ReproError("Invalid executable")
        if not isinstance(self.match, str) or not self.match.strip():
            raise ReproError("Provide a specific failure regex.")
        try:
            re.compile(self.match)
        except re.error as e:
            raise ReproError(f"Invalid failure regex: {e}") from e
        if not (0 < self.timeout <= 3600 and 0 < self.setup_timeout <= 3600):
            raise ReproError("Timeouts must be between 0 and 3600 seconds.")
        if self.exit_code is not None and not isinstance(self.exit_code, int):
            raise ReproError("Exit code must be an integer.")


@dataclass
class ProcessResult:
    code: int | None
    output: str
    timed_out: bool = False
    truncated: bool = False
    launch_failed: bool = False


@dataclass
class Trial:
    accepted: bool
    code: int | None
    reason: str
    signature: str = ""
    sites: tuple[tuple[str, int], ...] = ()


@dataclass
class Snapshot:
    files: dict[str, bytes]
    skipped: list[str]

    @property
    def size(self):
        return sum(map(len, self.files.values()))


def matches(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, p) for p in patterns)


def safe_path(name):
    for part in name.split("/"):
        if (
            not part
            or part.endswith((" ", "."))
            or any(
                ord(c) < 32
                or c in ':\\<>|?*"'
                or unicodedata.category(c) in ("Cf", "Cs")
                for c in part
            )
            or re.fullmatch(
                r"(?i)(?:con|nul|prn|aux|com[1-9¹²³]|lpt[1-9¹²³])",
                part.split(".")[0].rstrip(),
            )
        ):
            raise ReproError("Unsafe or non-portable project path")
    if name.count("/") > 100:
        raise ReproError("Excessive directory depth")


def validate_names(names):
    # Reject aliases on case-insensitive and Unicode-normalizing filesystems.
    seen = {}
    leaves = set(names)
    for name in leaves:
        safe_path(name)
        parts = name.split("/")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            key = unicodedata.normalize("NFC", prefix).casefold()
            if seen.setdefault(key, prefix) != prefix or (
                i < len(parts) and prefix in leaves
            ):
                raise ReproError("Conflicting project paths")


def read_snapshot(root: Path, exclude: list[str] | None = None) -> Snapshot:
    if root.is_symlink() or getattr(root, "is_junction", lambda: False)():
        raise ReproError("Linked project roots are unsupported")
    root = root.resolve()
    if not root.is_dir():
        raise ReproError(f"Not a project directory: {root}")
    excluded = exclude or []
    files: dict[str, bytes] = {}
    skipped: list[str] = []
    total = 0

    def fail(exc):
        raise ReproError("Cannot read project directory") from exc

    for current, dirs, names in os.walk(root, followlinks=False, onerror=fail):
        here = Path(current)
        for name in sorted(dirs[:]):
            p = here / name
            rel = p.relative_to(root).as_posix()
            if (
                p.is_symlink()
                or getattr(p, "is_junction", lambda: False)()
                or name.lower() in IGNORE_DIRS
                or matches(rel, excluded)
            ):
                dirs.remove(name)
                skipped.append(rel + "/")
        dirs.sort()
        for name in sorted(names):
            p = here / name
            rel = p.relative_to(root).as_posix()
            if (
                p.is_symlink()
                or not p.is_file()
                or name.lower() in IGNORE_NAMES
                or name.lower().startswith(".env")
                or p.suffix.lower() in IGNORE_SUFFIXES
                or matches(rel, excluded)
            ):
                skipped.append(rel)
                continue
            safe_path(rel)
            if p.stat().st_nlink > 1:
                raise ReproError("Exclude hard-linked files before capture")
            size = p.stat().st_size
            if len(files) >= MAX_FILES or total + size > MAX_BYTES:
                raise ReproError(
                    "Project exceeds 10,000 files or 100 MiB; use --exclude to narrow the scope."
                )
            with p.open("rb") as stream:
                data = stream.read(MAX_BYTES - total + 1)
            total += len(data)
            if total > MAX_BYTES:
                raise ReproError("Project exceeds the 100 MiB limit.")
            if any(ord(c) < 32 or c in ":\\" for c in rel):
                raise ReproError("Unsupported path characters")
            files[rel] = data
    if not files:
        raise ReproError("No project files remained after exclusions.")
    validate_names(files)
    return Snapshot(files, skipped)


def materialize(files: dict[str, bytes], root: Path):
    validate_names(files)
    root.mkdir(parents=True, exist_ok=True)
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def clean_env(home: Path) -> dict[str, str]:
    # Avoid passing common credential-bearing environment variables to child processes.
    home.mkdir(parents=True, exist_ok=True)
    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "LANG",
            "LC_ALL",
            "LC_CTYPE",
            "SYSTEMROOT",
            "WINDIR",
            "COMSPEC",
            "PATHEXT",
        )
        if k in os.environ
    }
    env.update(
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONIOENCODING="utf-8",
        PYTHONUTF8="1",
        npm_config_update_notifier="false",
        HOME=str(home),
        USERPROFILE=str(home),
        XDG_CONFIG_HOME=str(home / "config"),
        XDG_CACHE_HOME=str(home / "cache"),
        npm_config_cache=str(home / "npm-cache"),
        npm_config_audit="false",
        npm_config_fund="false",
        CI="true",
        NO_COLOR="1",
        FORCE_COLOR="0",
        TMPDIR=str(home),
        TMP=str(home),
        TEMP=str(home),
    )
    return env


def node_shim_argv(argv: list[str], env: dict[str, str]) -> list[str]:
    """Use npm's JS entry points rather than passing arguments through cmd.exe."""
    exe = shutil.which(argv[0], path=env.get("PATH"))
    if not exe:
        return argv
    shim = Path(exe)
    if shim.suffix.lower() not in (".cmd", ".bat"):
        return argv
    entries = {
        "tsc": ("typescript", "bin", "tsc"),
        "npm": ("npm", "bin", "npm-cli.js"),
        "npx": ("npm", "bin", "npx-cli.js"),
    }
    entry = entries.get(shim.stem.lower())
    if entry is None:
        return argv
    candidates = [shim.parent.joinpath("node_modules", *entry)]
    if shim.parent.name.lower() == ".bin":
        candidates.append(shim.parent.parent.joinpath(*entry))
    script = next((p for p in candidates if p.is_file()), None)
    node = shutil.which("node.exe", path=env.get("PATH"))
    if script is None or node is None:
        raise OSError("Cannot resolve npm command shim without a shell")
    return [node, str(script), *argv[1:]]


def run_process(
    argv: list[str], cwd: Path, env: dict[str, str], timeout: float
) -> ProcessResult:
    try:
        if os.name == "nt":
            argv = node_shim_argv(argv, env)
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            shell=False,
            start_new_session=os.name == "posix",
        )
    except OSError:
        return ProcessResult(None, "", launch_failed=True)
    data = bytearray()
    timed_out = False

    def drain():
        with proc.stdout as pipe:
            while chunk := pipe.read(65536):
                if len(data) <= MAX_OUTPUT:
                    data.extend(chunk[: MAX_OUTPUT + 1 - len(data)])

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        if os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        elif proc.poll() is None:
            proc.kill()
        proc.wait()
        reader.join(1)
    return ProcessResult(
        proc.returncode,
        data[:MAX_OUTPUT].decode(errors="replace").replace("\r\n", "\n"),
        timed_out,
        len(data) > MAX_OUTPUT or reader.is_alive(),
    )


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def normalized_output(output, project):
    clean = re.sub(r"\x1b\[[0-9;]*m", "", output)
    # Node reports file URLs, while Python and other tools use native paths.
    # Remove the unique temporary directory in both formats before hashing.
    # Windows tools may report the resolved long path instead of an 8.3
    # short path supplied by TEMP. Resolve aliases, but preserve the actual
    # relative throw site and error text.
    roots = [project]
    try:
        if project.is_symlink():
            target = project.parent / project.readlink()
            roots.append(target)
        resolved = project.resolve()
        if resolved != project or str(resolved) != str(project):
            roots.append(resolved)
    except (OSError, RuntimeError):
        pass
    variants = []
    for root in roots:
        if root.is_absolute():
            variants.append((root.as_uri(), "file://<project>"))
        variants.extend(((str(root), "<project>"), (root.as_posix(), "<project>")))
    variants.append(("/work/project", "<project>"))
    for old, new in sorted(set(variants), key=lambda pair: -len(pair[0])):
        clean = re.sub(
            re.escape(old) + r"(?=[/\\]|[\s:'\")]|$)",
            lambda _: new,
            clean,
            flags=re.IGNORECASE if os.name == "nt" else 0,
        )
    # Node's file URL escaping and Windows realpath can still differ from
    # pathlib. Match only this trial's exact random temporary directory,
    # never a generic project path or an arbitrary external file.
    if project.name == "project" and re.fullmatch(
        r"reprobridge-[a-z0-9_]{8}", project.parent.name
    ):
        suffix = re.escape(project.parent.name) + r"/project(?=/)"
        clean = re.sub(
            r"file://[^\s<>\"']*?/" + suffix,
            "file://<project>",
            clean,
            flags=re.IGNORECASE if os.name == "nt" else 0,
        )
    return clean


def compiler_diagnostic(clean, files):
    """Match diagnostics in project files. Keep error codes, messages and order."""
    primary = []
    sites = []
    for line in clean.splitlines():
        line = line.strip()
        m = re.fullmatch(
            r"(.{1,1024}?)\(([0-9]{1,9})(?:,[0-9]+)?\)\s*:\s*((?:fatal )?error(?: [A-Za-z]*[0-9]+)?:.*)",
            line,
        )
        if not m:
            m = re.fullmatch(
                r"([^:]{1,1024}):([0-9]{1,9})(?::[0-9]{1,9})?:\s*(.+)", line
            )
            if not m:
                continue
            if not re.match(r"(?:fatal )?error(?: [A-Za-z]*[0-9]+)?:", m[3]) and not m[
                1
            ].endswith(".go"):
                continue
        name = m[1].replace("\\", "/").removeprefix("<project>/").removeprefix("./")
        if name not in files or int(m[2]) < 1:
            return "", ()
        primary.append(f"{name}: {m[3].strip()}")
        sites.append((name, int(m[2])))
    return "\n".join(primary), tuple(sites)


def source_sites(clean, files):
    """Only anchor locations that point into the actual source snapshot."""
    sites = []
    for line in clean.splitlines():
        line = line.strip()
        m = re.match(r'File "([^"]+)", line ([0-9]{1,9})\b', line)
        if not m and line.startswith("at "):
            m = re.search(r"((?:file://)?<project>[/\\].+):([0-9]{1,9}):\d+\)?$", line)
        if not m and "error TS" in line:
            m = re.match(r"(.+)\(([0-9]{1,9}),\d+\):\s+error TS\d+:", line)
        if not m:
            continue
        path = m[1].replace("\\", "/")
        if path.startswith("file://"):
            path = unquote(path[7:])
        path = path.removeprefix("<project>/").removeprefix("./")
        if path in files and int(m[2]) > 0:
            sites.append((path, int(m[2])))
    return tuple(sites)


def signature(output, project):
    return diagnostic(normalized_output(output, project))


def pytest_diagnostic(clean, node, files):
    """Keep the selected failure. Drop progress, warnings and variable durations."""
    failed = [x[7:] for x in clean.splitlines() if x.startswith("FAILED ")]
    target = node.replace("\\", "/").removeprefix("./")
    if len(failed) != 1:
        return "", ()
    summary = failed[0].replace("\\", "/")
    if summary != target and not summary.startswith(target + " - "):
        return "", ()
    details = []
    locations = []
    for line in clean.splitlines():
        match = re.match(r"^(.+?\.py):([0-9]{1,9}): (?:in |[A-Za-z_])", line)
        if match:
            path = (
                match[1]
                .replace("\\", "/")
                .removeprefix("<project>/")
                .removeprefix("./")
            )
            if path in files:
                locations.append((path, int(match[2])))
        if re.match(r"^E\s+", line):
            details.append(line[1:].strip())
    if not details or not locations:
        return "", ()
    return "\n".join(["FAILED " + target, *details]), tuple(locations)


def diagnostic(clean):
    lines = [x.strip() for x in clean.splitlines() if x.strip()]
    diagnostics = []
    for x in lines:
        if re.match(
            r"^(?:[\w.]*Error|[\w.]*Exception|AssertionFailed|panic|fatal)(?: \[\w+\])?(?::|$)",
            x,
        ):
            diagnostics.append(x)
        elif re.search(r"\berror TS\d+:", x):
            diagnostics.append(re.sub(r"\(\d+,\d+\):", ":", x))
    if (
        "Traceback (most recent call last):" in clean
        and lines
        and lines[-1] not in diagnostics
    ):
        diagnostics.append(lines[-1])
    if diagnostics:
        # Preserve throw site across line deletions while ignoring line numbers.
        frames = re.findall(r'File "([^"]+)", line \d+(?:, in ([^\n]+))?', clean)
        if frames:
            filename, func = frames[-1]
            filename = re.sub(
                r"^.*[\\/](?:site|dist)-packages[\\/]", "<packages>/", filename
            )
            diagnostics.append("at " + filename.replace("\\", "/") + " " + func)
        else:
            frame = re.search(r"(?m)^\s+at (.+?):\d+:\d+\)?$", clean)
            if frame:
                diagnostics.append(
                    "at " + frame[1].rstrip(")") + (")" if "(" in frame[1] else "")
                )
    return "\n".join(diagnostics or lines)


def function_ranges(path, lines):
    if path.endswith(".py"):
        try:
            nodes = ast.parse("".join(lines)).body
        except (SyntaxError, ValueError, RecursionError):
            return []
        return [
            (min([n.lineno] + [a.lineno for a in n.decorator_list]) - 1, n.end_lineno)
            for n in nodes
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
    if Path(path).suffix.lower() not in {
        ".js",
        ".jsx",
        ".cjs",
        ".mjs",
        ".ts",
        ".tsx",
        ".mts",
        ".cts",
    }:
        return []
    spans = []
    end = 0
    for i, line in enumerate(lines):
        if i < end or not re.match(
            r"^(?:export )?(?:default )?(?:async )?function\s+\w+", line
        ):
            continue
        depth = 0
        for j in range(i, min(len(lines), i + 1000)):
            depth += lines[j].count("{") - lines[j].count("}")
            if depth == 0 and "}" in lines[j]:
                end = j + 1
                spans.append((i, end))
                break
    return spans


def container_args(config, project, name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:@-]*", config.image) or "," in str(
        project
    ):
        raise ReproError("Invalid image or mount path")
    args = [
        config.engine,
        "run",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "--network=none",
        "--read-only",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--memory=768m",
        "--cpus=1",
        "--pids-limit=96",
        "--log-driver=none",
        "--tmpfs",
        "/work:rw,exec,nosuid,nodev,size=256m,mode=1777",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=64m,mode=1777",
        "--mount",
        f"type=bind,src={project},dst=/input,readonly",
        "-e",
        "HOME=/tmp",
        "-e",
        "CI=true",
        "-e",
        "NO_COLOR=1",
        "--entrypoint",
        "/bin/sh",
        config.image,
        "-ec",
    ]
    # Merge streams before the engine transports them over separate channels.
    # Otherwise stdout can be inserted into an exception written to stderr.
    script = "exec 2>&1; mkdir /work/project && cd /work/project && cp -R /input/. . || exit 125; "
    if config.setup:
        import shlex

        script += "( exec " + shlex.join(config.setup) + " ) || exit 125; "
    return args + [script + 'exec "$@"', "rb", *config.command]


def trial(files: dict[str, bytes], config: Config, expected: int | None) -> Trial:
    if config.engine not in ("local", "podman", "docker"):
        raise ReproError("Select a container or explicitly trust local execution")
    with tempfile.TemporaryDirectory(prefix="reprobridge-") as tmp:
        base = Path(tmp).resolve()
        project = base / "project"
        materialize(files, project)
        env = clean_env(base / "home")
        if config.engine == "local":
            if config.overlay:
                env.update(PYTHONPATH=config.overlay, NODE_PATH=config.overlay)
            if config.setup:
                setup = run_process(config.setup, project, env, config.setup_timeout)
                if setup.launch_failed or setup.timed_out or setup.code != 0:
                    return Trial(False, None, "setup failed or timed out")
            command = config.command
            if command[0] == "python" and (
                config.pytest_node or command[1:3] == ["-I", "-S"]
            ):
                import sys

                command = [sys.executable, *command[1:]]
            result = run_process(command, project, env, config.timeout)
        else:
            if any(
                os.environ.get(key, "").startswith(("ssh:", "tcp:", "http:", "https:"))
                for key in ("DOCKER_HOST", "CONTAINER_HOST")
            ):
                raise ReproError("Use a local container engine")
            if not shutil.which(config.engine):
                raise ReproError("Container engine unavailable. Run doctor.")
            for path in [project, *project.rglob("*")]:
                path.chmod(0o755 if path.is_dir() else 0o644)
            name = "rb-" + uuid.uuid4().hex
            args = container_args(config, project, name)
            try:
                result = run_process(args, base, os.environ.copy(), config.timeout)
            finally:
                if "result" not in locals() or result.timed_out:
                    run_process(
                        [config.engine, "rm", "-f", name], base, os.environ.copy(), 5
                    )
            if result.code in (125, 126, 127, 137):
                return Trial(False, None, "container, image, setup or resource failure")
        if result.launch_failed:
            return Trial(False, None, "reproduction command could not launch")
        if result.timed_out:
            return Trial(False, result.code, "reproduction timed out")
        if result.truncated:
            return Trial(
                False, result.code, "output exceeded 1 MiB; narrow the command output"
            )
        if expected is None and result.code == 0:
            return Trial(
                False,
                result.code,
                "command succeeded; expected a nonzero exit (or use --exit-code 0)",
            )
        if expected is not None and result.code != expected:
            return Trial(False, result.code, "exit code changed")
        if not re.search(config.match, result.output, re.MULTILINE):
            return Trial(False, result.code, "failure regex did not match")
        if config.require_text and config.require_text not in result.output:
            return Trial(False, result.code, "required text missing")
        clean = normalized_output(result.output, project)
        if config.pytest_node:
            sig, sites = pytest_diagnostic(clean, config.pytest_node, files)
            if result.code != 1 or not sig:
                return Trial(
                    False,
                    result.code,
                    "Expected one failing pytest node. Check the exact node ID, install pytest and dependencies, and use the standard short traceback.",
                )
        else:
            sig, sites = (
                compiler_diagnostic(clean, files)
                if config.compiler_locations
                else ("", ())
            )
            if not sig:
                sites = source_sites(clean, files)
                sig = diagnostic(clean)
        if config.sites is not None and sites != config.sites:
            return Trial(False, result.code, "project source location changed")
        if config.overlay:
            sig = sig.replace(config.overlay, "<dependency>")
        if not sig or (config.fingerprint and digest(sig) != config.fingerprint):
            return Trial(False, result.code, "diagnostic changed or absent")
        return Trial(True, result.code, "matched", sig, sites)


class Reducer:
    def __init__(
        self,
        config: Config,
        expected: int,
        max_tests: int,
        report: Callable[[str], None] = lambda _: None,
    ):
        self.config = config
        self.expected = expected
        self.max_tests = max_tests
        self.tests = 0
        self.accepted = 0
        self.rejections = {}
        self.protected_edits = 0
        self.progress = []
        self.report = report

    def test(self, files: dict[str, bytes], config: Config | None = None) -> bool:
        if self.tests >= self.max_tests:
            return False
        self.tests += 1
        if self.tests % 10 == 0:
            self.report(
                f"Trials {self.tests}/{self.max_tests} · accepted {self.accepted}"
            )
        candidate_config = config or self.config
        result = trial(files, candidate_config, self.expected)
        if result.accepted:
            self.config = candidate_config
            self.accepted += 1
            self.progress.append(
                [self.tests, len(files), sum(map(len, files.values()))]
            )
        else:
            self.rejections[result.reason] = self.rejections.get(result.reason, 0) + 1
        return result.accepted

    def ddmin(self, items: list, accepts: Callable[[list], bool]) -> list:
        """Delete chunks, then individual items until stable or budget exhausted."""
        items = items[:]
        granularity = 2
        while items and self.tests < self.max_tests:
            width = math.ceil(len(items) / granularity)
            changed = False
            for start in range(0, len(items), width):
                if self.tests >= self.max_tests:
                    break
                candidate = items[:start] + items[start + width :]
                if accepts(candidate):
                    items = candidate
                    granularity = max(2, granularity - 1)
                    changed = True
                    break
            if not changed:
                if granularity >= len(items):
                    break
                granularity = min(len(items), granularity * 2)
        return items

    def reduce(
        self,
        files: dict[str, bytes],
        keep: list[str],
        reduce_lines: bool,
        shrink_json: bool = False,
        source_patterns: tuple[str, ...] = (),
    ) -> dict[str, bytes]:
        fixed = {
            p: v
            for p, v in files.items()
            if Path(p).name in MANIFESTS or matches(p, keep)
        }
        removable = sorted(set(files) - set(fixed))

        def check_files(paths: list[str]) -> bool:
            return self.test(fixed | {p: files[p] for p in paths})

        remaining = self.ddmin(removable, check_files)
        result = fixed | {p: files[p] for p in remaining}
        self.report(
            f"File reduction: {len(files)} -> {len(result)} files; {self.tests} trials."
        )
        if shrink_json:
            from .fixtures import reduce_fixtures

            reduce_fixtures(self, result, keep)
        if reduce_lines:
            from .languages import SOURCE_SUFFIXES

            for path in sorted(result):
                if self.tests >= self.max_tests:
                    break
                source = (
                    matches(path, source_patterns)
                    if source_patterns
                    else Path(path).suffix.lower() in SOURCE_SUFFIXES
                )
                if (
                    not source
                    or matches(path, keep)
                    or Path(path).name in MANIFESTS
                    or b"\0" in result[path]
                ):
                    continue
                original = result[path]
                if (
                    len(original) > 4 * 1024 * 1024
                    or max(original.count(b"\n"), original.count(b"\r")) > 100000
                ):
                    self.report(f"Skipped line edits for large source: {path}")
                    continue
                try:
                    # Python str.splitlines also splits on non-source separators.
                    lines = re.findall(
                        r"[^\r\n]*(?:\r\n|\n|\r|$)", original.decode("utf-8")
                    )[:-1]
                except UnicodeDecodeError:
                    continue
                if len(lines) < 2:
                    continue
                # Each edit is a subsequence of the original lines. Use indices
                # rather than text equality, including for duplicate statements.
                initial = self.config

                def render(indices):
                    return "".join(lines[i] for i in indices).encode("utf-8")

                def check_lines(indices):
                    cfg = initial
                    if initial.sites:
                        projected = []
                        for file, number in initial.sites:
                            if file == path:
                                pos = bisect_left(indices, number - 1)
                                if pos == len(indices) or indices[pos] != number - 1:
                                    self.protected_edits += 1
                                    return False
                                number = pos + 1
                            projected.append((file, number))
                        cfg = replace(initial, sites=tuple(projected))
                    return self.test(result | {path: render(indices)}, cfg)

                remaining_lines = list(range(len(lines)))
                for first, last in reversed(function_ranges(path, lines)):
                    if self.tests >= self.max_tests:
                        break
                    shorter = remaining_lines[:first] + remaining_lines[last:]
                    if check_lines(shorter):
                        remaining_lines = shorter
                new = render(self.ddmin(remaining_lines, check_lines))
                if new != original:
                    result[path] = new
                    self.report(
                        f"Line reduction: {path}: {len(original)} -> {len(new)} bytes."
                    )
        return result


# Deliberately conservative heuristics. No raw matching text is returned.
SECRET_PATTERNS = [
    (
        "email address",
        rb"(?i)(?<![a-z0-9._%+-])[a-z0-9._%+-]{1,64}@[a-z0-9.-]{1,190}\.[a-z]{2,24}\b",
    ),
    ("home directory", rb"(?i)(?:/(?:home|Users)/|[A-Z]:[\\/]+Users[\\/]+)[^/\\\s]+"),
    ("basic authorization", rb"(?i)\bbasic\s+[a-z0-9+/]{8,}={0,2}"),
    (
        "sensitive identifier",
        rb"""(?i)\b[a-z0-9_-]{1,80}[_-](?:token|secret|password|passwd|api[_-]?key)["']?\s*[:=]\s*["']?[^\s"',;}{]+""",
    ),
    (
        "session data",
        rb"""(?i)\b(?:cookie|sessionid|session_id|authorization|private_key|refresh_token|pwd)["']?\s*[:=]\s*["']?[^\s"',;}{]+""",
    ),
    ("embedded username", rb"(?i)\bhttps?://[^\s/@:]{1,256}@"),
    (
        "credential assignment",
        rb"""(?i)\b(?:token|password|passwd|secret|api[_-]?key|access[_-]?token|client[_-]?secret)["']?\s*[:=]\s*["']?[^\s"',;}{]+""",
    ),
    ("credential argument", rb"(?i)--(?:api[-_]key|password|token|secret)\b"),
    ("authorization header", rb"(?i)bearer\s+[a-z0-9_.-]{10,}"),
    ("private key", rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    (
        "GitHub token",
        rb"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b",
    ),
    ("AWS access key", rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    (
        "API token",
        rb"\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{15,})\b",
    ),
    (
        "JWT-like token",
        rb"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b",
    ),
    ("credential in URL", rb"(?i)\b[a-z][a-z0-9+.-]{0,30}://[^\s/:@]+:[^\s/@]+@"),
    (
        "possible hardcoded credential",
        rb"""(?i)\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|password|passwd|secret)\s*["']?\s*[:=]\s*["'][^"'\r\n]{8,}["']""",
    ),
]


def scan(files: dict[str, bytes]) -> list[dict]:
    findings = []
    for path, data in sorted(files.items()):
        try:
            if b"\0" in data:
                raise ValueError
            data.decode("utf-8")
        except ValueError:
            findings.append(
                {"file": path, "line": 1, "kind": "binary or non-UTF-8 content"}
            )
            if len(findings) >= 100:
                return findings
            continue
        for kind, pattern in SECRET_PATTERNS:
            offset, line = 0, 1
            for m in re.finditer(pattern, data):
                line += data.count(b"\n", offset, m.start())
                offset = m.start()
                findings.append(
                    {
                        "file": path,
                        "line": line,
                        "kind": kind,
                    }
                )
                if len(findings) >= 100:
                    return findings
    return findings


def write_json(path: Path, obj):
    path.write_text(
        json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def snapshot_hash(files):
    h = hashlib.sha256()
    for name, data in sorted(files.items()):
        h.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()
