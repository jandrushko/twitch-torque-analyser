"""
twitch_torque
~~~~~~~~~~~~~
Spike2 twitch-torque analysis tool — BIDS-compatible, modular GUI.

Package layout
--------------
dataset_session  — DatasetSession, FileEntry, status constants
io               — Spike2 file parsing (channels, markers, stim times, fs)
metrics          — calc_metrics() and all metric/column definitions
inspector        — TwitchInspectorWindow (interactive per-trial review)
exporter         — build_results_dataframe(), write_outputs()
filter_preview   — preview_and_choose_filter() popup
stage2           — Stage2Mixin (group analysis tab)
splash_screen    — SplashScreen shown on launch
app              — TwitchTorqueApp (main GUI, wires everything together)

Quickstart
----------
    python -m twitch_torque          # launch the GUI
    from twitch_torque import run_app; run_app()
"""

from .version import TOOL_VERSION

__version__ = TOOL_VERSION
__all__ = ["run_app", "TwitchTorqueApp"]


def _get_app_class():
    from .app import TwitchTorqueApp
    return TwitchTorqueApp


# Lazy attribute so importing the package doesn't drag in tkinter at top level
def __getattr__(name):
    if name == "TwitchTorqueApp":
        return _get_app_class()
    raise AttributeError(name)


def run_app():
    """Launch the Twitch Torque Analysis GUI."""
    import tkinter as tk

    # ── Splash screen first — appears before any heavy imports ────────────────
    from .splash_screen import show_splash
    splash = show_splash()

    # ── Heavy imports while splash is visible ─────────────────────────────────
    splash.update_message("Loading matplotlib…")
    import matplotlib
    matplotlib.use("TkAgg")
    import matplotlib.pyplot          # force full backend initialisation

    splash.update_message("Loading numpy / pandas…")
    # Imported now, for their load time to fall under the splash screen.
    import importlib
    importlib.import_module("numpy")
    importlib.import_module("pandas")
    # scipy is imported lazily (first file load) — pulling it here adds
    # ~0.5-1 s with no benefit since the app window is usable without it.

    splash.update_message("Building application…")
    from .app import TwitchTorqueApp as _App

    splash.update_message("Starting interface…")

    # ── Close splash, create real root, launch app ────────────────────────────
    splash.close()

    root = tk.Tk()
    root.withdraw()       # hide while __init__ builds the full UI
    _App(root)
    root.deiconify()
    root.mainloop()
