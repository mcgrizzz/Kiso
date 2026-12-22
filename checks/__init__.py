# A stand-in add-on that only carries Kiso, for the real-Anki checks next to it.

try:
    from aqt import mw
except ImportError:   # imported outside Anki
    mw = None

addon = None
calls = []   # what the add-on's options were called with, for check_addon.py
web_exports = r"web/.*"
settings_fail = False


def _start():
    import os
    if os.environ.get("KISO_CHECK_CRASH_ON_START"):   # check_crash.py: a start that crashes Anki
        import faulthandler
        faulthandler._sigsegv()   # a real segfault, as a broken Qt call gives (ctypes would catch one on Windows)
    return "feature"


def _settings():
    if settings_fail:
        raise RuntimeError("broken settings")
    calls.append("settings")


if mw is not None:
    from .fixture._kiso.addon import Addon

    # Every option: one that's renamed or removed fails here first, not in the add-ons that use it.
    addon = Addon(__name__, inner="fixture", start=_start, stop=lambda feature: calls.append(("stop", feature)),
                  settings=_settings, menu="Kiso check...", on_config=lambda _addon: calls.append("config"),
                  on_toggle=lambda _addon, enabled: calls.append(("toggle", enabled)),
                  after_reload=lambda _addon: calls.append("after_reload"), web_exports=lambda: web_exports,
                  log_also=("kisocheck.other",))
    addon.install()
