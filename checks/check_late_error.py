"""Real-Anki check that an error raised after check() returns still fails the run."""

import os
import subprocess
import sys


def launch():
    from kiso_dev.harness import run

    def check(app, shots, base):
        from aqt.qt import QTimer

        def late():
            raise RuntimeError("late callback")
        QTimer.singleShot(200, late)

    run(check, __doc__)


def main():
    proc = subprocess.run([sys.executable, __file__], capture_output=True, text=True, timeout=240,
                          env={**os.environ, "KISO_CHECK_CHILD": "1"})
    out = proc.stdout + proc.stderr
    assert "late callback" in out, out[-3000:]
    assert proc.returncode != 0 and "PASS: " not in proc.stdout, f"a late error passed (exit code {proc.returncode})"
    print("PASS: an error raised after a check returns still fails it.")


if __name__ == "__main__":
    launch() if os.environ.get("KISO_CHECK_CHILD") else main()
