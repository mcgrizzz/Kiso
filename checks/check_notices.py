"""Real-Anki check that KISO_STRICT_ANKI_NOTICES=1 fails a check whose add-on makes a deprecated Anki call."""

import os
import subprocess
import sys


def launch():
    """One check making a deprecated call, in this process (the parent runs it as a child)."""
    from kiso_dev.harness import run

    def check(app, shots, base):
        import anki._legacy

        def old():
            anki._legacy.print_deprecation_warning("old() is deprecated")
        old()

    run(check, __doc__)


def main():
    proc = subprocess.run([sys.executable, __file__], capture_output=True, text=True, timeout=240,
                          env={**os.environ, "KISO_CHECK_CHILD": "1", "KISO_STRICT_ANKI_NOTICES": "1"})
    out = proc.stdout + proc.stderr
    assert "PASS: Anki shut down cleanly." in out and "old() is deprecated" in proc.stdout, out[-3000:]
    assert proc.returncode == 1, f"a deprecated call passed strict mode (exit code {proc.returncode})"
    print("PASS: a deprecated Anki call fails a real-Anki check in strict mode.")


if __name__ == "__main__":
    launch() if os.environ.get("KISO_CHECK_CHILD") else main()
