"""Real-Anki check of closing Anki, or switching profile, while the settings are open: unsaved edits are asked about first."""

# isort: off
# kiso_dev.harness sets Qt up for offscreen use before aqt loads, so it comes first.
from kiso_dev.harness import js, pump, run, until

import aqt
from aqt import gui_hooks
from aqt.qt import sip
# isort: on

PAGE = """
Kiso.setup({ prefix: "kiso", pages: [{ id: "general", title: "General", icon: "close", slice: (cfg) => cfg.size,
                                       render: () => [pageHead("General")] }] });
function setSize(size) { draft.size = size; changed(); }
"""


def check(app, shots, base):
    from kisocheck.fixture._kiso import settings

    saves, finished, went_on, closing = [], [], [], []
    unload = aqt.mw.unloadProfile
    aqt.mw.unloadProfile = went_on.append
    gui_hooks.profile_will_close.append(lambda: closing.append(1))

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
                                      bridge=lambda _dialog, _web: Bridge(), geom_key="kisocheck",
                                      on_finished=lambda: finished.append(1))
        dialog.show()
        until(app, lambda: js(app, dialog.kiso_web, "window.kisoReady === true"), 10, "the settings page never finished loading")
        if size:
            js(app, dialog.kiso_web, f"setSize({size})")
            until(app, lambda: dialog.kiso_bridge.dirty, 10, "an edit didn't reach Python")
        return dialog

    def close_anki():
        aqt.mw.close()
        pump(app, 0.5)

    def click(dialog, button):
        until(app, lambda: js(app, dialog.kiso_web, f"!!document.getElementById('{button}')"), 5, "nothing was asked")
        js(app, dialog.kiso_web, f"document.getElementById('{button}').click()")
        pump(app, 0.5)

    open_settings()
    close_anki()
    assert len(went_on) == 1 and not settings.open_dialogs, "settings with nothing unsaved stayed open, or held Anki up"
    assert aqt.mw.unloadProfile == went_on.append, "Anki's own unloadProfile wasn't put back"
    print("PASS: settings with nothing unsaved close with Anki.")

    went_on.clear()
    open_settings()
    open_settings()
    close_anki()
    assert len(went_on) == 1 and not settings.open_dialogs, f"with two settings windows open, Anki went on {len(went_on)} times"

    went_on.clear()
    finished.clear()
    first, _second = open_settings(), open_settings()
    first.reject()
    close_anki()
    assert len(went_on) == 1 and not settings.open_dialogs, "with the first of two settings windows closed, the second wasn't closed with Anki"
    assert finished == [1, 1], "a settings window that was already closed was closed again with Anki"
    print("PASS: with two settings windows open, Anki goes on once.")

    dialog = open_settings(4)
    close_anki()
    click(dialog, "keepEditing")
    assert len(went_on) == 1 and settings.open_dialogs == [dialog]
    dialog.reject()
    click(dialog, "discardClose")
    assert len(went_on) == 1 and not settings.open_dialogs, "closing only the settings later closed Anki too"
    print("PASS: Keep editing keeps Anki open, also when the settings are closed later.")

    dialog = open_settings(9)
    close_anki()
    click(dialog, "saveClose")
    assert len(went_on) == 1 and settings.open_dialogs == [dialog], "Anki went on although the save failed"
    js(app, dialog.kiso_web, "setSize(4)")
    dialog.reject()
    click(dialog, "discardClose")
    assert len(went_on) == 1 and not settings.open_dialogs, "closing only the settings later closed Anki too"
    print("PASS: a save that fails keeps Anki open.")

    dialog = open_settings(4)
    close_anki()
    click(dialog, "discardClose")
    assert len(went_on) == 2 and not saves and not settings.open_dialogs
    print("PASS: Discard lets Anki go on, and saves nothing.")

    aqt.mw.unloadProfile = unload
    dialog = open_settings(7)
    aqt.mw.close()
    close_anki()
    assert not sip.isdeleted(aqt.mw) and aqt.mw.col, "Anki closed without asking"
    assert not closing, "add-ons were told the profile is closing before the answer"
    click(dialog, "saveClose")
    until(app, lambda: sip.isdeleted(aqt.mw), 30, "Anki didn't close after Save")
    assert saves == [{"size": 7}] and closing == [1], (saves, closing)
    print("PASS: closing Anki asks once, and Save saves and then closes it.")


if __name__ == "__main__":
    run(check, __doc__)
