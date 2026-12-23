"""Running new code without restarting Anki, for development.

`kiso sync` copies an add-on into Anki's add-ons folder and leaves a DEV_WATCH
file there. With that file present, DevWatch notices each sync and reloads the
add-on's inner package. Real installs never have the file.

It also picks up requests other dev commands leave beside it (`kiso shots` leaves
DEV_SHOTS): each is read, removed and handed to its handler, once.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Set, Tuple

MARKER = "DEV_WATCH"
SHOTS = "DEV_SHOTS"
WATCHED = (".py", ".js", ".css", ".html", ".json")


def source_stamp(folder: Path) -> Set[Tuple[Path, int, int]]:
    """Each of a package's files with its size and time: a cheap change signal."""
    stamp = set()
    for path in folder.rglob("*"):
        if path.suffix in WATCHED:
            try:
                st = path.stat()
                stamp.add((path, st.st_size, st.st_mtime_ns))
            except OSError:
                pass
    return stamp


def purge(package: str) -> int:
    """Forget a package and its submodules, so the next import reads them from disk."""
    names = [n for n in list(sys.modules) if n == package or n.startswith(package + ".")]
    for name in names:
        del sys.modules[name]
    return len(names)


class DevWatch:
    """Polls a package folder and calls on_change() once it changes and then
    holds still for a tick (a sync rewrites the whole tree; reloading mid-copy
    would import half of it)."""

    def __init__(self, folder: Path, on_change: Callable[[], None],
                 requests: Optional[Dict[str, Callable[[str], None]]] = None):
        self.folder = folder
        self.on_change = on_change
        self.requests = requests or {}
        self.stamp = source_stamp(folder)
        self.pending: Optional[Set[Tuple[Path, int, int]]] = None
        self.timer: Any = None

    def start(self, parent: Any, every_ms: int = 1000) -> None:
        from aqt.qt import QTimer

        self.timer = QTimer(parent)
        self.timer.timeout.connect(self.tick)
        self.timer.start(every_ms)

    def tick(self) -> None:
        for name, handle in self.requests.items():
            path = self.folder.parent / name
            try:
                text = path.read_text(encoding="utf-8")
                path.unlink()
            except OSError:
                continue
            handle(text)
        stamp = source_stamp(self.folder)
        if stamp == self.stamp:
            self.pending = None
            return
        if stamp != self.pending:
            self.pending = stamp
            return
        self.stamp, self.pending = stamp, None
        self.on_change()
