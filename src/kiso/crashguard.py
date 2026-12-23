"""A start that crashed Anki, not started again until the code changes.

Some failures can't be caught: a crash in native code (Qt, PyQt, a driver) ends Anki at once,
with no exception and nothing logged. If it happens while an add-on starts, every launch
crashes the same way. Anki's own updates replace the add-on's folder, mark and all.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Iterable, Optional
from uuid import uuid4

MARK = ".kiso_starting"
CODE = (".py", ".js", ".css", ".html")
SETTLE_MS = 5000
# Not the process id: in a sandbox such as Flatpak's, every launch can have the same one.
LAUNCH = vars(sys).setdefault("_kiso_launch", uuid4().hex)


def fingerprint(folders: Iterable[Path], files: Iterable[Path] = ()) -> str:
    digest = hashlib.sha1()
    paths = [p for folder in folders if folder.is_dir() for p in folder.rglob("*")
             if p.suffix in CODE and "__pycache__" not in p.parts]
    for path in sorted([*paths, *(f for f in files if f.is_file())]):
        try:
            st = path.stat()
        except OSError:
            continue
        digest.update(f"{path.as_posix()}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def last_crash(anki_base, mark: Path) -> str:
    """The thread that crashed, from the last crash in Anki's crash.log (Anki points Python's
    faulthandler there), if there was one since the start that left `mark`."""
    try:
        log = Path(anki_base) / "crash.log"
        if log.stat().st_mtime < mark.stat().st_mtime:
            return "Anki's crash.log has no stack for it."
        text = log.read_text(encoding="utf-8", errors="replace")
    except (OSError, TypeError):
        return "Anki's crash.log can't be read."
    start = max(text.rfind("Fatal Python error"), text.rfind("Windows fatal exception"))
    block = text[start:] if start >= 0 else ""
    current = block.find("Current thread")
    if current < 0:
        return "Anki's crash.log has no stack for it."
    lines = block[current:].splitlines()
    end = next((i for i, line in enumerate(lines) if i and not line.strip()), len(lines))
    return "The crashed thread, from Anki's crash.log:\n" + "\n".join(lines[:min(end, 40)])


class Guard:
    def __init__(self, base: Path):
        self.mark = base / MARK
        self.token = 0

    def crashed_before(self, code: str) -> bool:
        try:
            left, _, launch = self.mark.read_text(encoding="utf-8").partition(" ")
        except OSError:
            return False
        return left == code and launch.strip() != LAUNCH

    def starting(self, code: str) -> int:
        self.token += 1
        try:
            self.mark.write_text(f"{code} {LAUNCH}", encoding="utf-8")
        except OSError:
            pass
        return self.token

    def settled(self, token: Optional[int] = None) -> None:
        if not self.token or (token is not None and token != self.token):
            return
        try:
            self.mark.unlink(missing_ok=True)
        except OSError:
            pass
