"""Kiso's checks: `python tools/check.py`, or `--full` to add the real-Anki checks CI runs too."""

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACTIONLINT = shutil.which("actionlint", path=sysconfig.get_path("scripts"))
NPX = shutil.which("npx")


def run(*command) -> bool:
    print("$", *command, flush=True)
    return subprocess.run(command, cwd=ROOT).returncode == 0


def found(pattern: str, leave_out: frozenset = frozenset()) -> list:
    files = sorted(str(path) for path in ROOT.glob(pattern) if not leave_out & set(path.relative_to(ROOT).parts))
    if not files:
        sys.exit(f"Nothing matches {pattern}: if the files moved, update tools/check.py")
    return files


def other_kiso(name: str) -> str:
    """Why the package this Python imports, which is what the tests run, isn't this checkout's; empty if it is."""
    folders = Path(importlib.util.find_spec(name).origin).parent, ROOT / "src" / name
    installed, ours = ({p.relative_to(root): p.read_bytes() for p in root.rglob("*")
                        if p.is_file() and "__pycache__" not in p.parts} for root in folders)
    differ = sorted(str(path) for path in {*installed, *ours} if installed.get(path) != ours.get(path))
    if not differ:
        return ""
    return (f"This Python's {name} ({folders[0]}) isn't this checkout's, in {', '.join(differ[:5])}: run "
            "`pip install -e '.[dev]'` here. If you just installed it without -e, check package-data in pyproject.toml.")


def scripts() -> bool:
    files = [*found("src/kiso/web/**/*.js"), *found("userscripts/**/*.js")]
    silenced = [file for file in files if "@ts-nocheck" in Path(file).read_text(encoding="utf-8")]
    if silenced:
        print("Remove @ts-nocheck, which hides misspelled names, from", *silenced, file=sys.stderr)
        return False
    command = [NPX, "--yes", "--package=typescript@5.9.3", "tsc", "--allowJs", "--checkJs", "--noEmit", "--pretty", "false",
               "--target", "es2022",
               *files, *found("tools/globals.d.ts")]
    print("$", *command, flush=True)
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    errors = [line for line in result.stdout.splitlines() if "error TS" in line]
    if result.returncode and not errors:
        print(result.stdout + result.stderr, file=sys.stderr)
        return False
    # 2304 and 2552: unknown names. 1xxx: syntax. 5xxx and 6xxx: tsc's options and files.
    wrong = [line for line in errors if re.search(r"error TS(2304|2552|[156]\d{3}):", line)]
    print(*wrong, sep="\n", end="\n" if wrong else "")
    return not wrong


def real_anki(check: str) -> bool:
    print("$", sys.executable, check, flush=True)
    reported = False
    with subprocess.Popen([sys.executable, "-u", check], cwd=ROOT, stdout=subprocess.PIPE, text=True,
                          encoding="utf-8", errors="replace") as process:
        for line in process.stdout:
            print(line, end="", flush=True)
            reported |= line.startswith("PASS: ")
    if process.returncode == 0 and not reported:
        print(f"{check} printed no PASS line: does it call run() or main() at the end?", file=sys.stderr)
    return process.returncode == 0 and reported


def tests() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "tests.xml"
        # The legacy JUnit format includes the source file for each test.
        if not run(sys.executable, "-m", "pytest", "-q", "-o", "addopts=", "-o", "junit_family=legacy",
                   f"--junitxml={report}", "tests"):
            return False
        ran = {Path(case.attrib["file"]) for case in ET.parse(report).iter("testcase")
               if case.find("skipped") is None}
        expected = {path.relative_to(ROOT) for path in (ROOT / "tests").rglob("*.py")
                    if path.name not in {"__init__.py", "conftest.py"}}
        if not ran or expected - ran:
            print("No tests ran in these files. Check test names and skips:", *sorted(expected - ran), file=sys.stderr)
            return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="also run every script in checks/ in a real Anki")
    full = parser.parse_args().full
    missing = [name for name in ("ruff", "ty", "pytest", "aqt", "kiso", "kiso_dev") if not importlib.util.find_spec(name)]
    if missing or not ACTIONLINT:
        sys.exit(f"Missing {', '.join(missing or ['actionlint'])}: run `pip install -e '.[dev]'` with this Python ({sys.executable})")
    if not NPX:
        sys.exit("Missing npx: install Node from https://nodejs.org")
    for problem in filter(None, map(other_kiso, ("kiso", "kiso_dev"))):
        sys.exit(problem)
    # Left over in a shell, these drop tests or assertions, or check an add-on installed earlier.
    for name in [n for n in os.environ if n in ("PYTEST_ADDOPTS", "PYTHONOPTIMIZE") or n.startswith("KISO_CHECK_")]:
        del os.environ[name]
    os.environ["KISO_STRICT_ANKI_NOTICES"] = "1"

    passed = [run(sys.executable, "-m", "ruff", "check", ".")]
    with tempfile.TemporaryDirectory() as folder:
        # Their settings are all in these commands: a config file could only switch a check off.
        empty = Path(folder) / "empty.toml"
        empty.touch()
        # Anki supplies the runtime's Python and packages, so an import that works here can fail there.
        passed.append(run(sys.executable, "-m", "ty", "check", "--config-file", empty, "--python", sys.executable,
                          "--python-version", "3.10", "--ignore", "all", "--error", "import-not-found",
                          "--error", "missing-module-member", "--error", "missing-attribute", "src/kiso"))
        # Without shellcheck and pyflakes, which it runs only where they happen to be installed.
        passed.append(run(ACTIONLINT, "-config-file", empty, "-shellcheck=", "-pyflakes=", *found(".github/workflows/*.yml")))
    passed.append(scripts())
    passed.append(tests())
    if full:
        passed += [real_anki(check) for check in found("checks/**/*.py", frozenset({"__init__.py", "fixture"}))]
    if not all(passed):
        print("Checks FAILED.", file=sys.stderr)
        return 1
    print("All checks passed." if full else "Quick checks passed. The real-Anki checks were NOT run: use --full.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
