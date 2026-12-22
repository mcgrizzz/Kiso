"""Kiso's checks: `python tools/check.py`, or `--full` to add the real-Anki checks CI runs too."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*command) -> bool:
    print("$", *command, flush=True)
    return subprocess.run(command, cwd=ROOT).returncode == 0


def tests() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "tests.xml"
        # addopts is cleared so a saved filter can't narrow the run.
        if not run(sys.executable, "-m", "pytest", "-q", "-o", "addopts=", f"--junitxml={report}", "tests"):
            return False
        if all(case.find("skipped") is not None for case in ET.parse(report).iter("testcase")):
            print("pytest passed without running a test", file=sys.stderr)
            return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="also run every checks/check_*.py in a real Anki")
    full = parser.parse_args().full
    if missing := [tool for tool in ("ruff", "ty", "node") if not shutil.which(tool)]:
        sys.exit(f"Missing {', '.join(missing)}: `pip install -e '.[dev]'` installs ruff and ty; Node is at https://nodejs.org")
    os.environ.pop("PYTEST_ADDOPTS", None)
    os.environ["KISO_STRICT_ANKI_NOTICES"] = "1"

    passed = [run("ruff", "check", ".")]
    # Anki supplies the runtime's Python and packages, so an import that works here can fail there.
    passed.append(run("ty", "check", "--python", sys.executable, "--python-version", "3.10", "--ignore", "all",
                      "--error", "import-not-found", "--error", "missing-module-member", "--error", "missing-attribute", "src/kiso"))
    passed += [run("node", "--check", str(script)) for script in sorted(ROOT.glob("src/kiso/web/*.js"))]
    passed.append(tests())
    if full:
        passed += [run(sys.executable, str(check)) for check in sorted(ROOT.glob("checks/check_*.py"))]
    if not all(passed):
        print("Checks FAILED.", file=sys.stderr)
        return 1
    print("All checks passed." if full else "Quick checks passed. The real-Anki checks were NOT run: use --full.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
