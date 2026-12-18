"""
twitch_torque.tk_compat
~~~~~~~~~~~~~~~~~~~~~~~
Small cross-platform Tk helpers, ported from mep_cmap.tk_compat so the two
tools behave the same way.

Only the pieces the file queue needs are here.
"""

from __future__ import annotations


def is_aqua(widget) -> bool:
    """True when Tk is running on macOS's native windowing system."""
    try:
        return widget.tk.call("tk", "windowingsystem") == "aqua"
    except Exception:          # a widget without a live Tk
        return False


def bind_context_menu(widget, handler) -> None:
    """Bind *handler* to whatever counts as a right-click on this platform.

    Aqua numbers the mouse buttons differently from X11 and Windows: the
    RIGHT button arrives as Button-2, and Button-3 is the MIDDLE button. So
    the obvious bind("<Button-3>") listens, on a Mac, for a button most mice
    do not have, and the menu never opens.

    Control-click is not a separate button either. It arrives as Button-1
    with a modifier, so it needs its own binding.

    Bound per platform rather than binding all of them everywhere, so that
    middle-clicking a row on Windows or Linux does not start opening context
    menus that were never meant to appear there.
    """
    if is_aqua(widget):
        widget.bind("<Button-2>", handler)
        widget.bind("<Control-Button-1>", handler)
    else:
        widget.bind("<Button-3>", handler)


def bind_horizontal_wheel(widget) -> None:
    """Shift+wheel scrolls *widget* sideways.

    That is what anyone reaches for before dragging a scrollbar. Bound to the
    widget rather than the window so it does not hijack the wheel elsewhere.

    X11 reports the wheel as buttons 6/7 horizontally. Windows Tk does not
    know those numbers and REFUSES THE BIND -- "bad button number 6" at
    construction, which stops the window being built at all. So they are
    attempted rather than assumed: a binding that cannot exist on this
    platform is not an error, it is simply not that platform.
    """
    import tkinter as tk

    def _hwheel(event):
        d = event.delta
        if d:
            widget.xview_scroll(int(-d / 120) or (-1 if d > 0 else 1), "units")
        return "break"

    widget.bind("<Shift-MouseWheel>", _hwheel)

    for seq, direction in (("<Button-6>", -1), ("<Button-7>", 1)):
        try:
            widget.bind(seq,
                        lambda _e, _d=direction: widget.xview_scroll(_d, "units"))
        except tk.TclError:
            pass
