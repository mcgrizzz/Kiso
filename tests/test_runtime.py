import ast
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import aqt.main
import aqt.qt

from kiso import config, crashguard, devreload, hooks, settings, shots, toggle, ui


class FakeHook(list):
    """gui_hooks hooks are lists with append/remove."""


def test_a_guarded_callback_logs_instead_of_raising(caplog):
    def boom():
        raise RuntimeError("bad moment")
    with caplog.at_level(logging.ERROR):
        assert hooks.guard(boom, logging.getLogger("t"), "Renderer")() is None
    assert "Renderer failed" in caplog.text and "bad moment" in caplog.text


def test_a_failing_filter_passes_its_value_on(caplog):
    hook = FakeHook()
    subs = hooks.Subscriptions(logging.getLogger("t"))

    def boom(handled, message, context):
        raise RuntimeError("bad message")
    subs.filter(hook, boom, "Page message")
    with caplog.at_level(logging.ERROR):
        assert hook[0]((False, None), "x", None) == (False, None)
    assert "Page message failed" in caplog.text
    subs.remove_all()
    assert hook == []


def test_subscriptions_come_off_together():
    a, b = FakeHook(), FakeHook()
    subs = hooks.Subscriptions(logging.getLogger("t"))
    subs.add(a, lambda: 1)
    subs.add(b, lambda: 2)
    subs.add(None, lambda: 3)
    assert len(a) == len(b) == 1
    subs.remove_all()
    assert a == [] and b == []


def test_migrate_runs_newer_steps_then_fills_defaults():
    defaults = {"light": {"tint": False, "strength": 70}, "images": {}, "config_version": 3}

    def v2(cfg):
        cfg["light"] = {"tint": cfg.pop("tint", False)}

    def v3(cfg):
        cfg["light"]["strength"] = cfg["light"].pop("percent", 70)
    old = {"tint": True, "images": {"a.png": {"x": 10}}, "config_version": 1}
    cfg, changed = config.migrate(old, defaults, 3, [(3, v3), (2, v2)], free_form=["images"])
    assert changed and cfg == {"light": {"tint": True, "strength": 70}, "images": {"a.png": {"x": 10}},
                               "config_version": 3}
    assert old["config_version"] == 1
    assert config.migrate(cfg, defaults, 3, [(3, v3), (2, v2)]) == (cfg, False)
    fresh, _ = config.migrate({}, defaults, 3, [(2, v2)])
    assert fresh == defaults
    fresh["light"]["tint"] = True
    assert defaults["light"]["tint"] is False


def test_an_update_keeps_deleted_user_entries_and_values_of_another_type():
    defaults = {"images": {"sample.png": {}}, "light": {"tint": True}}
    cfg = {"images": {}, "light": "off", "config_version": 1}
    assert config.migrate(cfg, defaults, 1, free_form=["images"]) == (cfg, False)
    assert config.fill({}, defaults, free_form=["images"])


def test_filling_defaults_keeps_what_the_user_turned_off():
    cfg = {"on": False, "size": 0, "name": "", "tags": [], "extra": None}
    kept = dict(cfg)
    assert not config.fill(cfg, {"on": True, "size": 5, "name": "x", "tags": ["a"], "extra": 1}) and cfg == kept


def test_migration_leaves_nested_user_data_alone():
    old = {"items": {"a": [1]}, "config_version": 1}  # written by 39f79c9
    cfg, changed = config.migrate(old, {}, 2, [(2, lambda c: c["items"]["a"].append(2))])
    assert changed and cfg == {"items": {"a": [1, 2]}, "config_version": 2}
    assert old == {"items": {"a": [1]}, "config_version": 1}


def test_a_config_without_a_version_is_new_and_runs_no_steps():
    ran = []
    cfg, _ = config.migrate({"a": 1}, {}, 2, [(1, ran.append), (2, ran.append)])
    assert ran == [] and cfg == {"a": 1, "config_version": 2}


def test_going_back_a_version_and_forward_again_repeats_no_steps():
    ran = []
    cfg, changed = config.migrate({"a": 1, "config_version": 3}, {}, 2, [(2, ran.append)])
    assert not changed and cfg["config_version"] == 3
    config.migrate(cfg, {}, 3, [(2, ran.append), (3, ran.append)])
    assert ran == []


def test_load_writes_back_only_when_migrating_changed_something():
    written = []
    manager = SimpleNamespace(getConfig=lambda pkg: {"config_version": 1},
                              writeConfig=lambda pkg, cfg: written.append(cfg))
    cfg = config.load(manager, "x", lambda c: config.migrate(c, {"a": 1, "config_version": 1}, 1))
    assert cfg == {"a": 1, "config_version": 1} and written == [cfg]
    manager.getConfig = lambda pkg: cfg
    config.load(manager, "x", lambda c: config.migrate(c, {"a": 1, "config_version": 1}, 1))
    assert len(written) == 1


def test_toggle_reports_after_anki_has_written_it():
    meta = {"keshiki": True, "other": True}
    seen = []

    def anki_toggle(module, enable=None):
        meta[module] = not meta[module] if enable is None else enable
    manager = SimpleNamespace(toggleEnabled=anki_toggle, addon_meta=lambda module: SimpleNamespace(enabled=meta[module]))
    assert toggle.watch_own_toggle(manager, "keshiki", seen.append)
    manager.toggleEnabled("keshiki")
    manager.toggleEnabled("other", True)
    assert seen == [False] and meta == {"keshiki": False, "other": True}
    assert not toggle.watch_own_toggle(SimpleNamespace(), "keshiki", seen.append)


def test_bridge_dispatches_its_own_messages_only():
    class Page(settings.Bridge):
        prefix = "demo:"

        def op_echo(self, arg):
            return {"echo": arg}
    closed = []
    bridge = Page(close=lambda: closed.append(1))
    assert bridge.handle("domDone") is None
    assert bridge.handle("demo:" + json.dumps({"op": "echo", "arg": 5})) == {"echo": 5}
    assert "error" in bridge.handle("demo:" + json.dumps({"op": "nope"}))
    bridge.handle('demo:{"op": "dirty", "arg": true}')
    assert bridge.dirty
    bridge.handle('demo:{"op": "close"}')
    assert closed == [1] and not bridge.dirty


def test_page_html_inlines_the_shell_and_the_addons_parts():
    html = settings.page_html(css=[".mine{}"], js=["Kiso.setup({});"])
    assert "/*STYLE*/" not in html and "/*SCRIPT*/" not in html
    assert "--kiso-canvas" in html and ".mine{}" in html and "Kiso.setup({});" in html
    assert html.index("function call(") < html.index("Kiso.setup({});")


def test_purge_forgets_a_package_and_its_children():
    sys.modules["demo_pkg"] = SimpleNamespace()
    sys.modules["demo_pkg.child"] = SimpleNamespace()
    sys.modules["demo_pkg_other"] = SimpleNamespace()
    assert devreload.purge("demo_pkg") == 2
    assert "demo_pkg_other" in sys.modules
    del sys.modules["demo_pkg_other"]


def test_dev_watch_waits_for_a_quiet_tick(tmp_path):
    (tmp_path / "a.py").write_text("x = 1")
    fired = []
    watch = devreload.DevWatch(tmp_path, lambda: fired.append(1))
    watch.tick()
    assert fired == []
    (tmp_path / "b.py").write_text("y = 2")
    watch.tick()
    assert fired == []
    watch.tick()
    assert fired == [1]
    (tmp_path / "a.py").rename(tmp_path / "c.py")
    watch.tick()
    watch.tick()
    assert fired == [1, 1]
    watch.tick()
    watch.tick()
    assert fired == [1, 1]


def test_dev_watch_hands_each_request_over_once(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "a.py").write_text("x = 1")
    got = []
    watch = devreload.DevWatch(pkg, lambda: None, requests={devreload.SHOTS: got.append})
    watch.tick()
    assert got == []
    (tmp_path / devreload.SHOTS).write_text('{"id": "r1"}')
    watch.tick()
    watch.tick()
    assert got == ['{"id": "r1"}'] and not (tmp_path / devreload.SHOTS).exists()


def test_screenshot_names_are_plain():
    assert shots.slug("Day & time") == "day-time"
    assert shots.slug("Spirited Away Train · 3") == "spirited-away-train-3"
    assert shots.slug("") == shots.slug("景色") == "shot"
    assert len(shots.slug("x" * 80)) == 40


def test_a_run_goes_through_saved_then_narrow_or_one_size_asked_for(tmp_path):
    run = shots.Run(None, tmp_path, None, narrow=800)
    assert run.plan((1100, 780)) == [("saved", None), ("800px", (800, 780))]
    assert run.plan((700, 600)) == [("saved", None)]
    run = shots.Run(None, tmp_path, None, tour="readme", size=(960, 608))
    assert run.plan((1100, 780)) == [("960x608", (960, 608))] and run.tour == "readme"


def test_the_bridge_takes_screenshot_steps_only_during_a_run():
    bridge = settings.Bridge()
    assert "error" in bridge.handle('kiso:{"op": "kiso_shot", "arg": {}}')
    calls = []
    bridge.shooter = SimpleNamespace(shot=lambda arg: calls.append(("shot", arg)) or "a.png",
                                     size_done=lambda arg: calls.append(("done", arg)))
    assert bridge.handle('kiso:{"op": "kiso_shot", "arg": {"page": "p"}}') == "a.png"
    bridge.handle('kiso:{"op": "kiso_shots_done", "arg": {"errors": []}}')
    assert calls == [("shot", {"page": "p"}), ("done", {"errors": []})]


def test_when_ready_asks_until_the_page_says_yes(monkeypatch):
    monkeypatch.setattr(aqt.qt, "QTimer", SimpleNamespace(singleShot=lambda ms, fn: fn()))
    answers = iter([False, None, True])
    asked, done = [], []
    web = SimpleNamespace(evalWithCallback=lambda js, cb: (asked.append(js), cb(next(answers))))
    ui.when_ready(web, "typeof saveNow === 'function'", lambda: done.append(1))
    assert len(asked) == 3 and done == [1]

    gave_up, wanted = [], [True]

    def answer(js, cb):
        wanted[0] = False
        cb(True)
    ui.when_ready(SimpleNamespace(evalWithCallback=answer), "1", lambda: done.append(2),
                  still_wanted=lambda: wanted[0])
    assert done == [1]

    ui.when_ready(SimpleNamespace(evalWithCallback=lambda js, cb: cb(False)), "0", lambda: done.append(3),
                  timeout=0, on_timeout=lambda: gave_up.append(1))
    assert gave_up == [1] and done == [1]


def test_rebuild_reloads_the_toolbar_and_a_main_screen_only():
    calls = []
    mw = SimpleNamespace(state="overview", toolbar=SimpleNamespace(draw=lambda: calls.append("toolbar")),
                         moveToState=lambda state: calls.append(state))
    ui.rebuild_main_window(mw)
    mw.state = "profileManager"
    ui.rebuild_main_window(mw)
    assert calls == ["toolbar", "overview", "toolbar"]
    assert set(ui.MAIN_SCREENS) <= set(get_args(aqt.main.MainWindowState))


def test_the_runtime_imports_only_what_every_anki_has():
    for path in Path(config.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and not node.level else []
            other = {n.split(".")[0] for n in names} - sys.stdlib_module_names - {"anki", "aqt"}
            assert not other, f"{path.name} imports {other}: Kiso's runtime has only the standard library and Anki"


def test_the_fingerprint_follows_the_code_only(tmp_path):
    pkg = tmp_path / "inner"
    (pkg / "web").mkdir(parents=True)
    (pkg / "a.py").write_text("A = 1\n")
    (pkg / "web" / "page.js").write_text("1")
    (pkg / "data.json").write_text("{}")
    print_ = crashguard.fingerprint([pkg])
    (pkg / "data.json").write_text('{"changed": true}')
    (pkg / "__pycache__").mkdir()
    (pkg / "__pycache__" / "a.py").write_text("")
    assert crashguard.fingerprint([pkg]) == print_
    (pkg / "web" / "page.js").write_text("22")
    assert crashguard.fingerprint([pkg]) != print_


def test_the_guard_remembers_only_an_earlier_launchs_start(tmp_path):
    guard = crashguard.Guard(tmp_path)
    assert not guard.crashed_before("code")
    token = guard.starting("code")
    assert not guard.crashed_before("code")
    (tmp_path / crashguard.MARK).write_text("code 1")
    assert guard.crashed_before("code") and not guard.crashed_before("new code")
    guard.settled(token - 1)
    assert (tmp_path / crashguard.MARK).exists()
    guard.settled(token)
    assert not (tmp_path / crashguard.MARK).exists()


def test_the_guard_knows_a_new_launch_with_the_same_process_id(tmp_path):
    crash = ("import os, sys\nfrom pathlib import Path\nfrom kiso import crashguard\nos.getpid = lambda: 2\n"
             "guard = crashguard.Guard(Path(sys.argv[1]))\nprint(guard.crashed_before('code'), flush=True)\n"
             "guard.starting('code')\nos._exit(1)")
    launches = [subprocess.run([sys.executable, "-c", crash, str(tmp_path)], capture_output=True, text=True) for _ in range(2)]
    assert [launch.stdout.strip() for launch in launches] == ["False", "True"], launches


def test_quitting_without_a_start_keeps_the_crash_mark(tmp_path):
    (tmp_path / crashguard.MARK).write_text("code 1")
    guard = crashguard.Guard(tmp_path)
    guard.settled()
    assert guard.crashed_before("code")


def test_the_last_crash_is_the_thread_that_crashed(tmp_path):
    (tmp_path / "crash.log").write_text(
        "Fatal Python error: Segmentation fault\n\nCurrent thread 0x1 (most recent call first):\n  File \"old.py\"\n\n"
        "Windows fatal exception: access violation\n\nThread 0x2 (most recent call first):\n  File \"other.py\"\n\n"
        "Current thread 0x3 (most recent call first):\n  File \"addon.py\", line 9 in start\n  File \"main.py\"\n\n"
        "Extension modules: x\n")
    mark = tmp_path / crashguard.MARK
    mark.write_text("")
    os.utime(mark, (1000, 1000))
    got = crashguard.last_crash(tmp_path, mark)
    assert "addon.py" in got and "main.py" in got and "old.py" not in got and "other.py" not in got
    assert "Extension" not in got
    assert "can't be read" in crashguard.last_crash(tmp_path / "missing", mark)
    os.utime(tmp_path / "crash.log", (900, 900))
    assert "no stack for it" in crashguard.last_crash(tmp_path, mark), "an older crash was blamed"


def test_reload_retries_a_stop_check_that_raises(monkeypatch, caplog, tmp_path):
    from kiso import addon

    def broken():
        raise RuntimeError("still stopping")

    pending = object()
    monkeypatch.setattr(addon, "wait_until", lambda *args, **kwargs: pending)
    monkeypatch.setitem(sys.modules, "demo_addon", SimpleNamespace(__file__=str(tmp_path / "__init__.py")))
    app = addon.Addon("demo_addon", inner="demo", start=object, stop=lambda feature: broken)
    app.feature = object()
    assert app.reload().startswith("reloading once")
    assert "Stop check failed" in caplog.text and "still stopping" in caplog.text
    assert app.reload().startswith("a reload is already waiting")


def test_install_goes_on_when_web_exports_fail(monkeypatch, caplog, tmp_path):
    from kiso import addon

    def broken():
        raise RuntimeError("no exports")

    actions = []
    manager = SimpleNamespace(setConfigAction=lambda *args: actions.append("settings"),
                              setConfigUpdatedAction=lambda *args: actions.append("config"))
    monkeypatch.setattr(aqt, "mw", SimpleNamespace(addonManager=manager))
    monkeypatch.setattr(aqt.gui_hooks, "profile_did_open", FakeHook())
    monkeypatch.setitem(sys.modules, "demo_addon", SimpleNamespace(__file__=str(tmp_path / "__init__.py")))
    app = addon.Addon("demo_addon", inner="demo", start=object, settings=lambda: None, web_exports=broken)
    monkeypatch.setattr(app, "start", lambda: None)
    app.install()
    assert actions == ["settings", "config"] and len(aqt.gui_hooks.profile_did_open) == 1
    assert "no exports" in caplog.text
