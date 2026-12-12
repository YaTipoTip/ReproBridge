"""Run from the repository root after building dist/."""

from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import hashlib

root = Path(__file__).resolve().parents[1]
target = root.parent / "ReproBridge_1.0.0_RELEASE.zip"
with ZipFile(target, "w", ZIP_DEFLATED) as z:
    for name in [
        "assets",
        "examples",
        "reprobridge",
        "reports",
        "tests",
        "scripts",
        ".github",
        "dist",
    ]:
        for path in sorted((root / name).rglob("*")):
            if (
                path.is_file()
                and not path.is_symlink()
                and "__pycache__" not in path.parts
                and path.suffix not in {".pyc", ".pyo"}
            ):
                z.write(path, "ReproBridge/" + path.relative_to(root).as_posix())
    for p in [
        *sorted(root.glob("*.md")),
        root / "LICENSE",
        root / "pyproject.toml",
        root / "MANIFEST.in",
        root / ".gitignore",
    ]:
        z.write(p, "ReproBridge/" + p.name)
with ZipFile(target) as z:
    assert z.testzip() is None
    print(len(z.namelist()), "entries", hashlib.sha256(target.read_bytes()).hexdigest())
