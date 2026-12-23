"""Real-Anki check of the settings page: opening it, editing, saving, a save error, and closing with unsaved edits."""

# isort: off
# kiso_dev.harness sets Qt up for offscreen use before aqt loads, so it comes first.
from kiso_dev.harness import js, pump, run, until

import time

import aqt
from aqt.qt import QApplication, QEvent, QKeyEvent, Qt
# isort: on

HELPERS = ("S saved draft page call h icon ICONS clone same changed render pageHead radio slider help disclosure "
           "openModal closeModal confirmDialog")

PAGE = """
Kiso.setup({ prefix: "kiso", pages: [{
  id: "general", title: "General", icon: "close",
  slice: (cfg) => cfg.size,
  revert: (draft) => { draft.size = saved.size; },
  restore: (draft) => { draft.size = S.defaults.size; },
  render: () => [pageHead("General", "A page with <b>marks</b>."), h("div", { "data-field": "size", tabIndex: -1 },
    slider("Size", draft.size, 0, 10, "px", (size) => { draft.size = size; }))],
}] });
function setSize(value) {
  const input = document.querySelector("input[type=range]");
  input.value = value;
  input.dispatchEvent(new Event("input"));
}
"""


def check(app, shots, base):
    from kisocheck.fixture._kiso import settings

    saves, slow, broken = [], [0], []

    class Bridge(settings.Bridge):
        def op_state(self, _arg):
            if broken:
                raise OSError("config unreadable")
            return {"cfg": {"size": 3}, "defaults": {"size": 5}}

        def op_save(self, cfg):
            time.sleep(slow[0])
            if cfg["size"] == 9:
                return {"errors": [{"message": "Too big", "page": "general", "field": "size"}]}
            if cfg["size"] == 8:
                raise OSError("disk full")
            saves.append(cfg)
            return {"cfg": cfg}

    closed = []

    def open_settings():
        dialog = settings.make_dialog(aqt.mw, title="Kiso check", html=settings.page_html(js=[PAGE]),
                                      bridge=lambda _dialog, _web: Bridge(), geom_key="kisocheck",
                                      on_finished=lambda: closed.append(True))
        dialog.show()
        return dialog

    dialog = open_settings()
    web = dialog.kiso_web

    def press_escape():
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.postEvent(web.focusProxy(), QKeyEvent(kind, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        pump(app, 0.5)

    def page_shows(code, message):
        until(app, lambda: js(app, web, code), 10, message)

    page_shows("window.kisoReady === true", "the settings page never finished loading")
    missing = js(app, web, "[" + ", ".join(f"typeof {n} === 'undefined' && '{n}'" for n in HELPERS.split()) + "].filter(Boolean).join()")
    assert not missing, f"every add-on's page may use these: {missing}"
    page_shows("document.getElementById('save').disabled", "Save is on with nothing changed")
    assert js(app, web, "document.querySelector('.lead').textContent") == "A page with <b>marks</b>.", "text became HTML"
    js(app, web, "window.field = document.querySelector('input[type=range]'); field.focus(); setSize(7)")
    until(app, lambda: dialog.kiso_bridge.dirty, 10, "an edit didn't reach Python")
    assert js(app, web, "document.activeElement === field"), "an edit took the focus from its field"
    page_shows("!!document.querySelector('.dot') && !!document.getElementById('revertPage')", "no unsaved marks")
    js(app, web, "document.getElementById('save').click()")
    page_shows("document.getElementById('status').textContent === 'Saved'", "Save never finished")
    assert saves == [{"size": 7}], saves
    js(app, web, "document.getElementById('restorePage').click()")
    page_shows("draft.size === 5", "Restore defaults didn't")
    print("PASS: the settings page opens, tracks an edit, saves it and restores defaults.")

    js(app, web, "document.getElementById('cancel').click()")
    page_shows("draft.size === 7 && document.getElementById('save').disabled", "Cancel kept the edit")
    until(app, lambda: not dialog.kiso_bridge.dirty, 10, "Cancel left the window asking about unsaved edits")
    print("PASS: Cancel puts the saved settings back.")

    for close, answer in ((press_escape, "false"),
                          (lambda: js(app, web, "document.querySelector('.overlay').click()"), "false"),
                          (lambda: js(app, web, "document.getElementById('confirmNo').click()"), "false"),
                          (lambda: js(app, web, "document.getElementById('confirmYes').click()"), "true")):
        js(app, web, "window.answer = 'none'; confirmDialog({ title: 'Sure?' }).then((ok) => { window.answer = String(ok); })")
        close()
        page_shows(f"window.answer === '{answer}'", f"a confirmation didn't answer {answer}")
    print("PASS: a confirmation answers however it is closed.")

    js(app, web, "openModal(h('div', { className: 'dialog' }, 'A dialog'))")
    press_escape()
    assert not closed and js(app, web, "!document.getElementById('modal').firstChild"), "Esc on a dialog closed the window"
    js(app, web, "setSize(1)")
    until(app, lambda: dialog.kiso_bridge.dirty, 10, "an edit didn't reach Python")
    press_escape()
    dialog.reject()
    page_shows("document.getElementById('modal').childElementCount === 1", "closing asks more than once")
    press_escape()
    assert not closed and js(app, web, "!document.getElementById('modal').firstChild"), "Esc doesn't mean Keep editing"
    print("PASS: Esc closes only the dialog on top, and closing asks once.")

    slow[0] = 0.5
    js(app, web, "setSize(6); document.getElementById('save').click(); setTimeout(() => setSize(2), 100)")
    until(app, lambda: {"size": 6} in saves, 10, "Save never finished")
    page_shows("saved.size === 6 && draft.size === 2 && !document.getElementById('save').disabled", "the save dropped a later edit")
    slow[0] = 0
    js(app, web, "setSize(7); document.getElementById('save').click()")
    page_shows("saved.size === 7", "Save never finished")
    saves.clear()
    print("PASS: an edit made while saving is kept, and still unsaved.")

    js(app, web, "setSize(9); document.getElementById('save').click()")
    page_shows("document.getElementById('errors').textContent === 'Too big'", "the save error isn't shown")
    page_shows("document.activeElement.dataset.field === 'size'", "the save error didn't go to its field")
    print("PASS: a refused save shows its error and goes to the field.")

    js(app, web, "setSize(8); document.getElementById('save').click()")
    page_shows("document.getElementById('errors').textContent.includes('disk full')", "a save that failed says nothing")
    assert js(app, web, "draft.size === 8 && !document.getElementById('save').disabled"), "the failed save lost the edit"
    print("PASS: a save that fails unexpectedly says so and keeps the edit.")

    dialog.reject()
    page_shows("!!document.getElementById('saveClose')", "closing with unsaved edits didn't ask")
    js(app, web, "document.getElementById('errors').textContent = ''; document.getElementById('saveClose').click()")
    page_shows("document.getElementById('errors').textContent.includes('disk full')", "a failed save on closing says nothing")
    pump(app, 0.3)
    assert not closed, "the window closed although its save failed"
    assert js(app, web, "!document.getElementById('modal').firstChild"), "the prompt covers the error"
    print("PASS: Save in the close prompt keeps the window open when the save fails.")

    dialog.resize(700, 600)
    dialog.reject()
    page_shows("!!document.getElementById('discardClose')", "closing with unsaved edits didn't ask")
    assert not closed
    js(app, web, "document.getElementById('discardClose').click()")
    until(app, lambda: closed, 10, "Discard didn't close the window")
    assert not saves and dialog not in settings.open_dialogs
    print("PASS: closing with unsaved edits asks first, and Discard closes without saving.")

    broken.append(True)
    dialog = open_settings()
    assert (dialog.width(), dialog.height()) == (700, 600), "the window forgot its size"
    until(app, lambda: "config unreadable" in js(app, dialog.kiso_web, "document.getElementById('errors')?.textContent || ''"),
          10, "settings that couldn't be loaded left a blank page")
    assert js(app, dialog.kiso_web, "document.getElementById('save').disabled")
    dialog.reject()
    print("PASS: settings that can't be loaded say so.")


if __name__ == "__main__":
    run(check, __doc__)
