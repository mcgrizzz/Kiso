"""Real-Anki check of Kiso's runtime helpers: debounced timers, waiting for a page,
rebuilding the main window, and a reload that waits for a stop finishing later."""

# isort: off
# kiso_dev.harness sets Qt up for offscreen use before aqt loads, so it comes first.
from kiso_dev.harness import pump, run, until

import logging
import threading
import time

import aqt
from aqt import gui_hooks
# isort: on


def check(app, shots, base):
    from kisocheck.fixture._kiso import hooks, ui

    mw = aqt.mw
    subs = hooks.Subscriptions(logging.getLogger("kisocheck"))

    calls = []
    later = subs.debounce(mw, lambda: calls.append(time.monotonic()), "Check debounce")
    for _ in range(5):
        later.restart(0.1)
        pump(app, 0.03)
    assert calls == [] and later.pending
    until(app, lambda: calls, 2)
    pump(app, 0.2)
    assert len(calls) == 1 and not later.pending
    later.restart(0.1)
    subs.remove_all()
    pump(app, 0.3)
    assert len(calls) == 1
    print("PASS: a debounced call runs once after the burst, and remove_all stops a pending one.")

    ticks = []

    def tick():
        ticks.append(1)
        raise RuntimeError("bad tick")
    subs.timer(mw, 20, tick, "Check timer")
    until(app, lambda: len(ticks) > 2, 5, "a repeating timer stopped after its callback raised")
    subs.remove_all()
    ticks.clear()
    pump(app, 0.2)
    assert not ticks, "remove_all left a repeating timer running"
    print("PASS: a repeating timer outlives a failing callback, and remove_all stops it.")

    done, gave_up = [], []
    ui.when_ready(mw.web, "window.kisoFlag === 1", lambda: done.append(1), every_ms=20)
    pump(app, 0.2)
    assert done == []
    mw.web.eval("window.kisoFlag = 1")
    until(app, lambda: done, 5)
    ui.when_ready(mw.web, "false", lambda: done.append(2), timeout=0.2, on_timeout=lambda: gave_up.append(1))
    until(app, lambda: gave_up, 5)
    assert done == [1]
    print("PASS: when_ready waits for the page's condition, and gives up after its timeout.")

    loads = []

    def on_content(web_content, context):
        loads.append(type(context).__name__)
    gui_hooks.webview_will_set_content.append(on_content)
    try:
        ui.rebuild_main_window(mw)
        until(app, lambda: "DeckBrowser" in loads and "TopToolbar" in loads, 10, f"pages not rebuilt: {loads}")
    finally:
        gui_hooks.webview_will_set_content.remove(on_content)
    print("PASS: rebuild_main_window reloads the toolbar and the current screen.")

    check_reload(app)


def check_reload(app):
    from kisocheck.fixture._kiso.addon import Addon

    mw = aqt.mw
    starts = []

    def start():
        starts.append(1)
        return len(starts)

    def late_stop(_feature):
        stopped = threading.Event()
        threading.Thread(target=lambda: mw.taskman.run_on_main(stopped.set)).start()
        return stopped.is_set

    addon = Addon("kisocheck", inner="fixture", start=start, stop=late_stop)
    addon.start()
    results = []
    message = addon.reload(then=results.append)
    assert message.startswith("reloading once"), message
    assert addon.reload().startswith("a reload is already waiting")
    assert len(starts) == 1
    until(app, lambda: results, 5, "the reload never finished")
    assert results[0].startswith("reloaded") and len(starts) == 2, (results, starts)
    print("PASS: a reload waits for a stop that needs the main thread, without blocking it.")

    stopped = threading.Event()
    slow = Addon("kisocheck", inner="fixture", start=start, stop=lambda _f: stopped.is_set)
    slow.stop_timeout = 0.3
    slow.start()
    results = []
    slow.reload(then=results.append)
    until(app, lambda: results, 5, "the reload never gave up")
    assert "didn't stop" in results[0] and len(starts) == 3, (results, starts)
    print("PASS: a reload gives up when the old feature doesn't stop, and starts nothing.")

    results = []
    message = slow.reload(then=results.append)
    assert message.startswith("reloading once") and len(starts) == 3, f"new code started beside the old: {message}"
    until(app, lambda: results, 5, "the second reload never gave up")
    assert "didn't stop" in results[0] and len(starts) == 3, (results, starts)
    stopped.set()
    assert slow.reload().startswith("reloaded") and len(starts) == 4
    print("PASS: reloading again after that still waits for the old feature, and works once it has stopped.")

    now = Addon("kisocheck", inner="fixture", start=start)
    now.start()
    assert now.reload().startswith("reloaded") and len(starts) == 6
    print("PASS: a feature that stops at once reloads at once.")

    from kisocheck.fixture._kiso import ui

    hits, gave_up = [], []
    assert ui.wait_until(mw, lambda: True, lambda: hits.append("now")) is None and hits == ["now"]
    flag = threading.Event()
    threading.Thread(target=lambda: mw.taskman.run_on_main(flag.set)).start()
    ui.wait_until(mw, flag.is_set, lambda: hits.append("later"))
    ui.wait_until(mw, lambda: 1 / 0, lambda: hits.append("never"), timeout=0.2, on_timeout=lambda: gave_up.append(1))
    until(app, lambda: "later" in hits and gave_up, 5, "wait_until never answered")
    assert hits == ["now", "later"]
    print("PASS: wait_until answers at once, after main-thread work, or gives up (a raising check counts as not yet).")
    check_failed_start(app)
    check_failed_config()
    check_crash_guard(app)


def check_failed_start(app):
    from kisocheck.fixture._kiso.addon import Addon

    def broken():
        raise RuntimeError("broken start")

    addon = Addon("kisocheck", inner="fixture", start=broken)
    logged = []
    addon.log = type("Log", (), {"exception": lambda _self, message, *args: logged.append(message % args)})()
    addon.start()
    assert addon.feature is None and logged == ["kisocheck failed to start"], logged
    message = addon.reload()
    assert message.startswith("reload failed") and "broken start" in message, message
    addon._start = lambda: "fixed"
    assert addon.reload().startswith("reloaded") and addon.feature == "fixed"
    print("PASS: a start that raises is logged, Anki carries on, and a reload says it failed.")


def check_failed_config():
    from kisocheck.fixture._kiso.addon import Addon

    def broken(_addon):
        raise RuntimeError("broken config")

    addon = Addon("kisocheck", inner="fixture", start=object, on_config=broken)
    marker = addon.base / "DEV_WATCH"
    marker.touch()
    addon._profile_open()
    marker.unlink()
    assert addon.watch, "a failing on_config left the dev watch off, so its fix can't be reloaded"
    addon.watch.timer.stop()
    print("PASS: a failing on_config is logged, and the dev watch starts anyway.")


def check_crash_guard(app):
    from kisocheck.fixture._kiso import crashguard
    from kisocheck.fixture._kiso.addon import Addon

    starts = []
    addon = Addon("kisocheck", inner="fixture", start=lambda: starts.append(1) or len(starts))
    mark = addon.base / crashguard.MARK
    code = crashguard.fingerprint([addon.base / "fixture"], [addon.base / "__init__.py"])
    crashguard.SETTLE_MS = 300
    addon.start()
    assert starts == [1] and mark.read_text().startswith(code)
    until(app, lambda: not mark.exists(), 5, "the mark stayed after the start settled")
    mark.write_text(f"{code} 1")
    addon.start()
    assert starts == [1] and addon.held_back and addon.feature is None
    assert "didn't start" in addon.reload(), "a held-back reload claimed to have started"
    import aqt.utils
    asked, ask = [], aqt.utils.askUser
    aqt.utils.askUser = lambda text, **kw: asked.append(text) or True
    try:
        addon._offer_start()
    finally:
        aqt.utils.askUser = ask
    assert "closed Anki unexpectedly" in asked[0] and starts == [1, 1] and not addon.held_back
    until(app, lambda: not mark.exists(), 5)
    mark.write_text(f"{code} 1")
    (addon.base / "fixture" / "new_code.py").write_text("X = 1\n")
    addon.start()
    assert len(starts) == 3 and not addon.held_back
    until(app, lambda: not mark.exists(), 5)
    addon.held_back = True
    aqt.utils.askUser = lambda text, **kw: bool(addon.reload())
    try:
        addon._offer_start()
    finally:
        aqt.utils.askUser = ask
    assert len(starts) == 4, "the add-on was started twice"
    until(app, lambda: not mark.exists(), 5)
    addon.guard = crashguard.Guard(addon.base / "fixture")
    crashguard.SETTLE_MS = 100
    addon.start()
    crashguard.SETTLE_MS = 60000
    addon.start()
    pump(app, 0.5)
    assert addon.guard.mark.exists(), "an older start's timer cleared a newer start's mark"
    addon.guard.settled()
    print("PASS: a start that crashed Anki isn't run again with the same code: the next launch offers it, new code starts.")


if __name__ == "__main__":
    run(check, __doc__)
