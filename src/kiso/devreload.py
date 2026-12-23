from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Set, Tuple

MARKER = "DEV_WATCH"
SHOTS = "DEV_SHOTS"
WATCHED = (".py", ".js", ".css", ".html", ".json")


def source_stamp(folder: Path) -> Set[Tuple[Path, int, int]]:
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
    names = [n for n in list(sys.modules) if n == package or n.startswith(package + ".")]
    for name in names:
        del sys.modules[name]
    return len(names)


class DevWatch:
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
