"""Real-Anki check of `kiso shots`: the request, the walk through the pages, and what's left afterwards."""

# isort: off
# kiso_dev.harness sets Qt up for offscreen use before aqt loads, so it comes first.
from kiso_dev.harness import addon, js, run, until

import json

import aqt
# isort: on

from kiso_dev import shots as command

PAGE = """
const plain = (id) => ({ id, title: id, icon: "close", slice: (cfg) => cfg, render: () => [pageHead(id)] });
Kiso.setup({ prefix: "kiso", pages: [plain("first"), plain("second")], shots: {
  second: async ({ shot }) => { openModal(h("div", { className: "dialog" }, "A dialog")); await shot("dialog", { wait: 0 }); },
  readme: async ({ shot }) => { await shot("cover", { wait: 0 }); throw new Error("tour trouble"); },
} });
"""


def check(app, shots, base):
    module = addon()
    size = (900, 600)
    opened = []

    (module.addon.base / "DEV_WATCH").touch()
    module.addon._profile_open()
    assert module.addon.reload().startswith("reloaded")   # the watch now runs an older copy of Kiso than the settings
    from kisocheck.fixture._kiso import settings

    class Bridge(settings.Bridge):
        def op_state(self, _arg):
            return {"cfg": {}, "defaults": {}}

    def open_settings():
        dialog = settings.make_dialog(aqt.mw, title="Kiso check", html=settings.page_html(js=[PAGE]),
                                      bridge=lambda _dialog, _web: Bridge(), geom_key="kisocheck", size=size)
        opened.append(dialog)
        dialog.show()

    module.addon._settings = open_settings
    dest = module.addon.base

    def ask(run_id, **options):
        out = command.request(dest, run_id=run_id, **options)
        until(app, (out / "done.json").is_file, 30, f"{run_id} never finished")
        return out, command.wait(dest, out)

    out, result = ask("all")
    assert result == {"files": ["saved-001-first-first.png", "saved-002-second-dialog.png",
                                "800px-003-first-first.png", "800px-004-second-dialog.png"], "errors": []}, result
    assert all((out / name).stat().st_size for name in result["files"])
    until(app, lambda: not settings.open_dialogs, 5, "the run left its window open")
    assert (opened[0].width(), opened[0].height()) == size, "the run's narrow size was kept"
    print("PASS: kiso shots grabs every page at both sizes, then closes the window at its saved size.")

    _, result = ask("tour", tour="readme", size=(640, 480))
    assert result == {"files": ["640x480-001-readme-cover.png"], "errors": ["640x480: readme: tour trouble"]}, result
    print("PASS: --tour and --size grab that tour alone, and report its error.")

    open_settings()
    mine = settings.open_dialogs[-1]
    until(app, lambda: js(app, mine.kiso_web, "window.kisoReady === true"), 10, "the settings page never finished loading")
    mine.kiso_bridge.dirty = True
    _, result = ask("busy")
    assert not result["files"] and "is open" in json.dumps(result["errors"]), result
    assert settings.open_dialogs == [mine] and mine.kiso_bridge.dirty, "the run touched the user's settings window"
    mine.kiso_bridge.dirty = False
    mine.reject()
    print("PASS: a settings window already open is left alone.")


if __name__ == "__main__":
    run(check, __doc__)
