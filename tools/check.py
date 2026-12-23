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


def found(pattern: str) -> list:
    """The files a check is for. None means they moved, and the check would pass without looking."""
    files = sorted(str(path) for path in ROOT.glob(pattern))
    if not files:
        sys.exit(f"Nothing matches {pattern}: if the files moved, update tools/check.py")
    return files


def scripts() -> bool:
    """Syntax errors and unknown names in the browser scripts. TypeScript's type errors are left
    out: this is plain JavaScript. What the host page provides is declared in tools/globals.d.ts."""
    command = [NPX, "--yes", "--package=typescript@5.9.3", "tsc", "--allowJs", "--checkJs", "--noEmit", "--pretty", "false",
               "--target", "es2022",
               *found("src/kiso/web/*.js"), *found("userscripts/*.js"), *found("tools/globals.d.ts")]
    print("$", *command, flush=True)
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    errors = [line for line in result.stdout.splitlines() if "error TS" in line]
    if result.returncode and not errors:
        print(result.stdout + result.stderr, file=sys.stderr)   # tsc itself didn't run
        return False
    # 2304 and 2552: unknown names. 1xxx: syntax. 5xxx and 6xxx: tsc's options and files.
    wrong = [line for line in errors if re.search(r"error TS(2304|2552|[156]\d{3}):", line)]
    print(*wrong, sep="\n", end="\n" if wrong else "")
    return not wrong


def real_anki(check: str) -> bool:
    """One checks/check_*.py. It must report a PASS: a file that never calls its check exits 0 too."""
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
        # addopts is cleared so a saved filter can't narrow the run.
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
    parser.add_argument("--full", action="store_true", help="also run every checks/check_*.py in a real Anki")
    full = parser.parse_args().full
    # This Python's own copies, at the versions pyproject.toml pins, not whichever is first on PATH.
    missing = [name for name in ("ruff", "ty", "pytest", "aqt") if not importlib.util.find_spec(name)]
    if missing or not ACTIONLINT:
        sys.exit(f"Missing {', '.join(missing or ['actionlint'])}: run `pip install -e '.[dev]'` with this Python ({sys.executable})")
    if not NPX:
        sys.exit("Missing npx: install Node from https://nodejs.org")
    os.environ.pop("PYTEST_ADDOPTS", None)
    os.environ["KISO_STRICT_ANKI_NOTICES"] = "1"

    passed = [run(sys.executable, "-m", "ruff", "check", ".")]
    # Anki supplies the runtime's Python and packages, so an import that works here can fail there.
    passed.append(run(sys.executable, "-m", "ty", "check", "--python", sys.executable, "--python-version", "3.10", "--ignore", "all",
                      "--error", "import-not-found", "--error", "missing-module-member", "--error", "missing-attribute", "src/kiso"))
    # Without shellcheck and pyflakes, which it runs only where they happen to be installed.
    passed.append(run(ACTIONLINT, "-shellcheck=", "-pyflakes=", *found(".github/workflows/*.yml")))
    passed.append(scripts())
    passed.append(tests())
    if full:
        passed += [real_anki(check) for check in found("checks/check_*.py")]
    if not all(passed):
        print("Checks FAILED.", file=sys.stderr)
        return 1
    print("All checks passed." if full else "Quick checks passed. The real-Anki checks were NOT run: use --full.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
