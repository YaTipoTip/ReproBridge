"""Read a case without extracting an untrusted ZIP or executing its helper files."""

import json
import re
import stat
import zipfile
import zlib
from pathlib import Path

from .core import MAX_BYTES, MAX_FILES, ReproError, read_snapshot, validate_names

META = "reprobridge.json"
EXTRAS = {"verify.py", "_reprobridge_core.py", "ISSUE.md", "report.html", "LICENSE"}
META_LIMIT = 2 * 1024 * 1024
LIMIT = MAX_BYTES + 6 * 1024 * 1024


def zip_case(path):
    data = {}
    if not path.is_file() or path.stat().st_size > LIMIT + 4 * 1024 * 1024:
        raise ReproError("Invalid or oversized ZIP")
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > MAX_FILES + 6 or sum(i.file_size for i in infos) > LIMIT:
                raise ReproError("ZIP exceeds case limits")
            validate_names([i.filename for i in infos])
            for i in infos:
                name = i.filename
                if (
                    name in data
                    or name != i.orig_filename
                    or stat.S_IFMT(i.external_attr >> 16) not in (0, stat.S_IFREG)
                    or i.flag_bits & 1
                    or i.compress_type not in (0, 8)
                    or not (
                        name.startswith("project/") or name in EXTRAS or name == META
                    )
                ):
                    raise ReproError("Unsupported ZIP entry")
                data[name] = z.read(i)
    except (
        zipfile.BadZipFile,
        NotImplementedError,
        RuntimeError,
        EOFError,
        zlib.error,
    ) as exc:
        raise ReproError("Damaged or unsupported ZIP") from exc
    files = {k[8:]: v for k, v in data.items() if k.startswith("project/")}
    if not files or len(files) > MAX_FILES or sum(map(len, files.values())) > MAX_BYTES:
        raise ReproError("Missing project or oversized input")
    return files, data.get(META, b"")


def read_case(path: Path):
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ReproError("Linked bundles are unsupported")
    if path.is_dir():
        meta = path / META
        if meta.is_symlink() or not meta.is_file() or meta.stat().st_nlink != 1:
            raise ReproError("Invalid case manifest")
        with meta.open("rb") as stream:
            raw = stream.read(META_LIMIT + 1)
        snap = read_snapshot(path / "project")
        if snap.skipped:
            raise ReproError("Unexpected excluded files in bundle")
        files = snap.files
    else:
        files, raw = zip_case(path)
    if not raw or len(raw) > META_LIMIT:
        raise ReproError("Missing or oversized manifest")
    m = json.loads(raw.decode("utf8"))
    if not isinstance(m, dict) or not isinstance(m.get("config"), dict):
        raise ReproError("Invalid manifest")
    c = m["config"]
    if m.get("version") in ("2.0.0", "2.1.0") or "project_sha256" in m:
        if not re.fullmatch("[0-9a-f]{64}", m.get("project_sha256", "")):
            raise ReproError("Invalid project checksum")
    if not all(
        isinstance(m.get(k, ""), str)
        for k in ("title", "expected", "error", "execution", "version")
    ):
        raise ReproError("Invalid case description")
    if not isinstance(c.get("pytest_node", ""), str) or (
        c.get("pytest_node") and c["command"][-1] != c["pytest_node"]
    ):
        raise ReproError("Invalid pytest selector")
    if not isinstance(m.get("progress", []), list) or not all(
        isinstance(row, list)
        and len(row) == 3
        and all(type(x) is int and 0 <= x <= 2**31 for x in row)
        for row in m.get("progress", [])
    ):
        raise ReproError("Invalid progress history")
    if not isinstance(m.get("before_sizes", {}), dict) or not all(
        type(x) is int and x >= 0 for x in m.get("before_sizes", {}).values()
    ):
        raise ReproError("Invalid file sizes")
    rejected = m.get("rejections", {})
    if not isinstance(rejected, dict) or not all(
        type(n) is int and n >= 0 for n in rejected.values()
    ):
        raise ReproError("Invalid rejection statistics")
    fields = {
        "command",
        "setup",
        "timeout",
        "setup_timeout",
        "exit_code",
        "fingerprint",
    }
    if m.get("version") != "1.0.0" or "sites" in c:
        fields.update({"sites", "require_text"})
        if not isinstance(c.get("sites"), list):
            raise ReproError("Missing source locations")
    if "compiler_locations" in c:
        fields.add("compiler_locations")
    if "pytest_node" in c:
        fields.add("pytest_node")
    if (
        set(c) != fields
        or not re.fullmatch("[0-9a-f]{64}", c["fingerprint"])
        or type(c["exit_code"]) is not int
        or not all(type(c[k]) in (float, int) for k in ("timeout", "setup_timeout"))
        or not all(type(n) is int and n >= 0 for n in m["stats"].values())
    ):
        raise ReproError("Invalid case configuration")
    return files, m
