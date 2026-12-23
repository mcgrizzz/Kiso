try:
    from aqt import mw
except ImportError:
    mw = None

addon = None
calls = []
web_exports = r"web/.*"
settings_fail = False


def _start():
    import os
    if os.environ.get("KISO_CHECK_CRASH_ON_START"):
        import faulthandler
        faulthandler._sigsegv()   # a real segfault, as a broken Qt call gives (ctypes would catch one on Windows)
    if os.environ.get("KISO_CHECK_BROKEN"):
        raise RuntimeError("broken start")
    from . import fixture
    return getattr(fixture, "FEATURE", "feature")


def _settings():
    if settings_fail:
        raise RuntimeError("broken settings")
    calls.append("settings")


if mw is not None:
    from .fixture._kiso.addon import Addon

    addon = Addon(__name__, inner="fixture", start=_start, stop=lambda feature: calls.append(("stop", feature)),
                  settings=_settings, menu="Kiso check...", on_config=lambda _addon: calls.append("config"),
                  on_toggle=lambda _addon, enabled: calls.append(("toggle", enabled)),
                  after_reload=lambda _addon: calls.append("after_reload"), web_exports=lambda: web_exports,
                  log_also=("kisocheck_other",))
    addon.install()
