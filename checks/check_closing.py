"""Real-Anki check of closing Anki, or switching profile, while the settings are open: unsaved edits are asked about first."""

# isort: off
# kiso_dev.harness sets Qt up for offscreen use before aqt loads, so it comes first.
from kiso_dev.harness import js, pump, run, until

import aqt
from aqt.qt import sip
# isort: on

PAGE = """
Kiso.setup({ prefix: "kiso", pages: [{ id: "general", title: "General", icon: "close", slice: (cfg) => cfg.size,
                                       render: () => [pageHead("General")] }] });
function setSize(size) { draft.size = size; changed(); }
"""


def check(app, shots, base):
    from kisocheck.fixture._kiso import settings

    saves, went_on = [], []

    class Bridge(settings.Bridge):
        def op_state(self, _arg):
            return {"cfg": {"size": 3}, "defaults": {"size": 5}}

        def op_save(self, cfg):
            if cfg["size"] == 9:
                raise OSError("disk full")
            saves.append(cfg)
            return {"cfg": cfg}

    def open_settings(size=None):
        dialog = settings.make_dialog(aqt.mw, title="Kiso check", html=settings.page_html(js=[PAGE]),
                                      bridge=lambda _dialog, _web: Bridge(), geom_key="kisocheck")
        dialog.show()
        until(app, lambda: js(app, dialog.kiso_web, "window.kisoReady === true"), 10, "the settings page never finished loading")
        if size:
            js(app, dialog.kiso_web, f"setSize({size})")
            until(app, lambda: dialog.kiso_bridge.dirty, 10, "an edit didn't reach Python")
        return dialog

    def close_all():
        aqt.mw.closeAllWindows(lambda: went_on.append(1))
        pump(app, 0.5)

    def click(dialog, button):
        until(app, lambda: js(app, dialog.kiso_web, f"!!document.getElementById('{button}')"), 5, "nothing was asked")
        js(app, dialog.kiso_web, f"document.getElementById('{button}').click()")
        pump(app, 0.5)

    open_settings()
    close_all()
    assert went_on == [1] and not settings.open_dialogs, "settings with nothing unsaved stayed open, or held Anki up"
    print("PASS: settings with nothing unsaved close with Anki.")

    went_on.clear()
    open_settings()
    open_settings()
    close_all()
    assert went_on == [1] and not settings.open_dialogs, f"with two settings windows open, Anki went on {len(went_on)} times"
    print("PASS: with two settings windows open, Anki goes on once.")

    dialog = open_settings(4)
    close_all()
    click(dialog, "keepEditing")
    assert went_on == [1] and settings.open_dialogs == [dialog]
    dialog.reject()
    click(dialog, "discardClose")
    assert went_on == [1] and not settings.open_dialogs, "closing only the settings later closed Anki too"
    print("PASS: Keep editing keeps Anki open, also when the settings are closed later.")

    dialog = open_settings(9)
    close_all()
    click(dialog, "saveClose")
    assert went_on == [1] and settings.open_dialogs == [dialog], "Anki went on although the save failed"
    js(app, dialog.kiso_web, "setSize(4)")
    dialog.reject()
    click(dialog, "discardClose")
    assert went_on == [1] and not settings.open_dialogs, "closing only the settings later closed Anki too"
    print("PASS: a save that fails keeps Anki open.")

    dialog = open_settings(4)
    close_all()
    click(dialog, "discardClose")
    assert went_on == [1, 1] and not saves and not settings.open_dialogs
    print("PASS: Discard lets Anki go on, and saves nothing.")

    dialog = open_settings(7)
    aqt.mw.close()
    aqt.mw.close()
    pump(app, 0.5)
    assert not sip.isdeleted(aqt.mw) and aqt.mw.col, "Anki closed without asking"
    click(dialog, "saveClose")
    until(app, lambda: sip.isdeleted(aqt.mw), 30, "Anki didn't close after Save")
    assert saves == [{"size": 7}], saves
    print("PASS: closing Anki asks once, and Save saves and then closes it.")


if __name__ == "__main__":
    run(check, __doc__)
