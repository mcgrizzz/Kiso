"""A settings page: one HTML page in an AnkiWebView dialog, talking to Python over pycmd.

The page is Kiso's shell (web/shell.*: sidebar, footer with Save and Cancel,
unsaved-change tracking, per-page Revert and Restore defaults, asking before
closing with unsaved edits, error messages that jump to their field) plus the
add-on's own pages, registered with Kiso.setup() in its script.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional, Tuple

WEB = Path(__file__).resolve().parent / "web"
open_dialogs: List[Any] = []


def page_html(css: Iterable[str] = (), js: Iterable[str] = ()) -> str:
    """The whole page, inlined: Kiso's shell, then the add-on's own CSS and scripts
    (as text). Nothing is served, so no web exports are needed."""
    def read(name):
        return (WEB / name).read_text(encoding="utf-8")
    return (read("shell.html")
            .replace("/*STYLE*/", read("shell.css") + "".join(css))
            .replace("/*SCRIPT*/", read("shell.js") + "".join(js)))


class Bridge:
    """Answers the page's call(op, arg) by running op_<op>(arg). Messages carry
    `prefix` so the bridge ignores Anki's own (and other add-ons') pycmd traffic.

    The shell itself uses op_state (returns at least {"cfg": ..., "defaults": ...}),
    op_save (returns {"cfg": saved} or {"errors": [{message, page, field}]}),
    op_dirty and op_close; the add-on adds the rest."""

    prefix = "kiso:"
    shooter: Any = None
    stay: Optional[Callable[[], None]] = None

    def __init__(self, *, close: Optional[Callable[[], None]] = None):
        self.close = close
        self.dirty = False

    def handle(self, cmd: str) -> Any:
        if not cmd.startswith(self.prefix):
            return None
        try:
            msg = json.loads(cmd[len(self.prefix):])
            return getattr(self, "op_" + msg["op"])(msg.get("arg"))
        except Exception as exc:
            logging.getLogger(type(self).__module__).exception("Settings request failed")
            return {"error": str(exc)}

    def op_dirty(self, value) -> None:
        self.dirty = bool(value)

    def op_kiso_shot(self, arg) -> str:
        if self.shooter is None:
            raise RuntimeError("no screenshot run has this window")
        return self.shooter.shot(arg or {})

    def op_kiso_shots_done(self, arg) -> None:
        if self.shooter is not None:
            self.shooter.size_done(arg or {})

    def op_kiso_stay(self, _arg) -> None:
        if self.stay:
            self.stay()

    def op_close(self, _arg) -> None:
        self.dirty = False
        if self.close:
            self.close()


def make_dialog(mw: Any, *, title: str, html: str, bridge: Callable[[Any, Any], Bridge], geom_key: str,
                size: Tuple[int, int] = (1100, 780), on_finished: Optional[Callable[[], None]] = None) -> Any:
    """The settings dialog, not yet shown. `bridge(dialog, webview)` builds the bridge,
    for side effects that need either. Closing with X or Esc while there are
    unsaved edits asks the page first, and so does closing Anki or switching profile, which
    waits for the answer; the bridge's close() closes for real."""
    from aqt.qt import QDialog, QTimer, QVBoxLayout
    from aqt.utils import disable_help_button, restoreGeom, saveGeom
    from aqt.webview import AnkiWebView

    class SettingsDialog(QDialog):
        kiso_web: Any
        kiso_bridge: Bridge
        kiso_then: Optional[Callable[[], None]] = None

        def reject(self):   # X / Esc
            if self.kiso_bridge.dirty:
                self.kiso_web.eval("askClose()")
            else:
                super().reject()

        def stay(self):
            self.kiso_then = None

    dlg = SettingsDialog(mw)
    dlg.setWindowTitle(title)
    disable_help_button(dlg)
    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(0, 0, 0, 0)
    web = AnkiWebView(parent=dlg, title=title)
    layout.addWidget(web)
    dlg.kiso_web = web
    dlg.kiso_bridge = bridge(dlg, web)
    if dlg.kiso_bridge.close is None:
        # Deferred so the bridge's reply reaches the page before the page goes.
        dlg.kiso_bridge.close = lambda: QTimer.singleShot(0, dlg.accept)
    dlg.kiso_bridge.stay = dlg.stay
    web.set_bridge_command(dlg.kiso_bridge.handle, dlg)
    web.stdHtml(html, context=dlg)
    open_dialogs.append(dlg)
    unload = mw.unloadProfile

    # Not Anki's dialog manager: it asks windows only after profile_will_close, when add-ons have already shut down.
    def ask_then_unload(onsuccess):
        if dlg not in open_dialogs:
            return unload(onsuccess)
        dlg.kiso_then = lambda: unload(onsuccess)
        dlg.raise_()
        dlg.activateWindow()
        dlg.reject()

    mw.unloadProfile = ask_then_unload

    def finished(_result):
        if dlg in open_dialogs:
            open_dialogs.remove(dlg)
        if mw.unloadProfile is ask_then_unload:
            mw.unloadProfile = unload
        if dlg.kiso_then:
            QTimer.singleShot(0, dlg.kiso_then)
        saveGeom(dlg, geom_key)
        if on_finished:
            on_finished()
        web.cleanup()

    dlg.finished.connect(finished)
    dlg.resize(*size)
    restoreGeom(dlg, geom_key)
    return dlg
