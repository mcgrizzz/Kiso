"""Real-Anki check of Addon's options, on the stand-in add-on as Anki loaded it: its settings from the Tools
menu and the Config button, its config, reload, switch and log."""

# isort: off
# kiso_dev.harness sets Qt up for offscreen use before aqt loads, so it comes first.
from kiso_dev.harness import addon, run

import logging

import aqt
# isort: on


def check(app, shots, base):
    module = addon()
    calls, manager = module.calls, aqt.mw.addonManager
    assert not aqt.mw.pm.check_for_updates(), "with a newer Anki out, its update question would stop every check"
    assert module.addon.feature == "feature" and "config" in calls, calls

    [action] = [a for a in aqt.mw.form.menuTools.actions() if a.text() == "Kiso check..."]
    calls.clear()
    action.trigger()
    config_button = manager.configAction("kisocheck")
    assert config_button() is not False and calls == ["settings", "settings"], calls
    module.settings_fail = True
    assert config_button() is False, "Anki opens its JSON editor only when the Config action returns False"
    print("PASS: the Tools menu and Config button open the settings, and broken settings fall back to Anki's editor.")

    calls.clear()
    manager.configUpdatedAction("kisocheck")({})
    assert calls == ["config"], calls

    assert manager.getWebExports("kisocheck") == r"web/.*"
    module.web_exports = r"new/.*"
    calls.clear()
    (module.addon.base / "fixture" / "__init__.py").write_text("FEATURE = 'new feature'\n")
    message = module.addon.reload()
    assert module.addon.feature == "new feature", "the reload ran the old code"
    assert message.startswith("reloaded") and calls == [("stop", "feature"), "config", "after_reload"], (message, calls)
    assert manager.getWebExports("kisocheck") == r"new/.*", "the reload kept the old code's web exports"
    print("PASS: a reload stops the feature, starts it again, and registers the new code's web exports.")

    calls.clear()
    manager.toggleEnabled("kisocheck", False)
    manager.toggleEnabled("kisocheck", True)
    assert calls == [("toggle", False), ("toggle", True)], calls
    module.addon._profile_open()
    logging.getLogger("kisocheck_other").warning("from the other logger")
    log = (base / "logs" / "addons" / "kisocheck" / "kisocheck.log").read_text(encoding="utf-8")
    assert "broken settings" in log and log.count("from the other logger") == 1, log
    print("PASS: the add-on hears its switch in Tools > Add-ons, and logs to its own file.")

    from kisocheck.fixture._kiso import config

    def load():
        return config.load(manager, "kisocheck", lambda cfg: config.migrate(cfg, {"size": 1}, 1))
    assert load() == {"size": 1, "config_version": 1}
    manager.writeConfig("kisocheck", {"size": 9, "config_version": 1})
    assert load()["size"] == 9 and manager.addonMeta("kisocheck")["config"]["size"] == 9
    print("PASS: a saved config is kept, though the add-on has no config.json.")


if __name__ == "__main__":
    run(check, __doc__)
