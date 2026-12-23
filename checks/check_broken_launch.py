"""Real-Anki check of an add-on whose start fails at launch: its log file says why, and its settings still open."""

# isort: off
# kiso_dev.harness sets Qt up for offscreen use before aqt loads, so it comes first.
from kiso_dev.harness import addon, run

import os

import aqt
# isort: on


def check(app, shots, base):
    module = addon()
    log = (base / "logs" / "addons" / "kisocheck" / "kisocheck.log").read_text(encoding="utf-8")
    assert module.addon.feature is None and "broken start" in log, log
    print("PASS: a start that fails at launch is in the add-on's log file.")

    [action] = [a for a in aqt.mw.form.menuTools.actions() if a.text() == "Kiso check..."]
    action.trigger()
    aqt.mw.addonManager.configAction("kisocheck")()
    assert module.calls.count("settings") == 2, module.calls
    print("PASS: the Tools menu and Config button still open its settings.")


if __name__ == "__main__":
    os.environ["KISO_CHECK_BROKEN"] = "1"
    run(check, __doc__)
