"""Vendoring: an add-on's third-party libraries, unpacked from pure-Python wheels into lib/shared.

Anki installs one archive on every platform, so only pure-Python (none-any) wheels are taken.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Iterator, List, Tuple

from .project import Project

COMPILED = (".so", ".pyd", ".dylib")
LICENCES = ("license", "licence", "copying", "notice")


def canonical(name: str) -> str:
    """PEP 503 normalisation, to match lockfile names to wheel file names."""
    return re.sub(r"[-_.]+", "-", name).lower()


def read_lockfile(path: Path) -> List[Tuple[str, str]]:
    pins = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "==" not in line:
            raise SystemExit(f"{path.name}: not an exact pin: {raw.strip()!r}")
        name, version = (part.strip() for part in line.split("==", 1))
        pins.append((name, version))
    if not pins:
        raise SystemExit(f"{path.name} pins nothing")
    return pins


def download(project: Project) -> None:
    """Fetch the pinned wheels into the cache. pip only accepts none-any wheels with these flags,
    so a package without a pure wheel fails here instead of shipping a platform's binary."""
    project.wheel_cache.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "pip", "download", "--no-deps", "-r", str(project.vendor_lockfile),
           "--only-binary=:all:", "--implementation", "py", "--abi", "none", "--platform", "any",
           "--python-version", project.vendor_python, "-d", str(project.wheel_cache)]
    if subprocess.run(cmd).returncode:
        raise SystemExit("Downloading the vendored wheels failed (see pip's output above)")


def find_wheel(cache: Path, name: str, version: str) -> Path:
    matches = [w for w in cache.glob("*.whl")
               if len(w.name.split("-")) >= 3 and canonical(w.name.split("-")[0]) == canonical(name)
               and w.name.split("-")[1] == version]
    if not matches:
        raise SystemExit(f"No cached wheel for {name}=={version}; vendor without --offline")
    if len(matches) > 1:
        raise SystemExit(f"Several cached wheels for {name}=={version}: {sorted(m.name for m in matches)}")
    if not matches[0].name.endswith("-none-any.whl"):
        raise SystemExit(f"{matches[0].name} isn't a pure-Python wheel; refusing to vendor it")
    return matches[0]


def wanted(zf: zipfile.ZipFile) -> Iterator[Tuple[str, str]]:
    for name in zf.namelist():
        if name.endswith("/"):
            continue
        top, _, rest = name.partition("/")
        if top.endswith(".data"):
            if rest.startswith("purelib/"):
                yield name, rest.partition("/")[2]
        elif top.endswith(".dist-info"):
            inside = rest.lower().split("/")
            if any(part.startswith(LICENCES) for part in inside):
                yield name, name
        else:
            yield name, name


def unpack(wheel: Path, dest: Path) -> None:
    with zipfile.ZipFile(wheel) as zf:
        for name, target in wanted(zf):
            out = dest / target
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(zf.read(name))


def compiled_files(folder: Path) -> List[Path]:
    return [p for p in folder.rglob("*") if p.suffix in COMPILED]


def vendor(project: Project, offline: bool = False) -> List[Path]:
    if not offline:
        download(project)
    wheels = [find_wheel(project.wheel_cache, name, version) for name, version in read_lockfile(project.vendor_lockfile)]
    project.vendor_manifest.unlink(missing_ok=True)
    shutil.rmtree(project.vendor_dir, ignore_errors=True)
    project.vendor_dir.mkdir(parents=True)
    for wheel in wheels:
        unpack(wheel, project.vendor_dir)
    compiled = compiled_files(project.vendor_dir)
    if compiled:
        raise SystemExit("Compiled files in lib/shared: " + ", ".join(str(p.relative_to(project.root)) for p in compiled))
    entries = [{"name": w.name.split("-")[0], "version": w.name.split("-")[1], "wheel": w.name,
                "sha256": hashlib.sha256(w.read_bytes()).hexdigest()} for w in sorted(wheels, key=lambda w: w.name.lower())]
    project.vendor_manifest.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    return wheels


def current(project: Project) -> bool:
    if not (project.vendor_dir.is_dir() and project.vendor_manifest.is_file()):
        return False
    try:
        entries = json.loads(project.vendor_manifest.read_text(encoding="utf-8"))
    except ValueError:
        return False
    have = {(canonical(e["name"]), e["version"]) for e in entries}
    if have != {(canonical(n), v) for n, v in read_lockfile(project.vendor_lockfile)}:
        return False
    for wheel in (project.wheel_cache / e["wheel"] for e in entries):
        if wheel.is_file():
            with zipfile.ZipFile(wheel) as zf:
                if not all((project.vendor_dir / target).is_file() for _, target in wanted(zf)):
                    return False
    return True


def ensure(project: Project) -> bool:
    if not project.vendor or current(project):
        return False
    vendor(project)
    return True


def audit(project: Project) -> int:
    cmd = [sys.executable, "-m", "pip_audit", "-r", str(project.vendor_lockfile), "--disable-pip", "--no-deps"]
    for advisory in project.audit_ignore:
        cmd += ["--ignore-vuln", advisory]
    return subprocess.run(cmd).returncode
