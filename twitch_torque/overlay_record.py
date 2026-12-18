"""
twitch_torque.overlay_record
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The inspector's overlays (overlays.py) as data instead of pixels.

``RecordingAxes`` stands in for a matplotlib Axes and records each call the
overlay code makes (lines, points, arrows, shaded areas, text) as a plain
dict. The browser edition draws those on its own canvas, so the marks and
metrics it shows are drawn by the same code as the desktop's inspector and
its PNG figures, not by a second copy of it.

Only the calls overlays.py makes are supported; anything else raises, so a
new kind of overlay cannot silently go missing from the browser.
"""

from __future__ import annotations
import math

import numpy as np

#: Stands for ``ax.transAxes``: coordinates as fractions of the axes.
AXES_FRACTION = "axes"


def _num(v):
    v = float(v)
    return v if math.isfinite(v) else None


def _nums(vs):
    return [_num(v) for v in np.asarray(vs, dtype=float).ravel()]


class RecordingAxes:
    """Records drawing calls as dicts in ``items`` (in call order)."""

    transAxes = AXES_FRACTION

    def __init__(self):
        self.items: list = []

    def _add(self, kind, **kw):
        kw = {k: v for k, v in kw.items() if v is not None}
        kw["kind"] = kind
        self.items.append(kw)

    def axvline(self, x, color=None, ls=None, lw=None, label=None, **_):
        self._add("vline", x=_num(x), color=color, ls=ls, lw=lw, label=label)

    def axhline(self, y, color=None, ls=None, lw=None, label=None, **_):
        self._add("hline", y=_num(y), color=color, ls=ls, lw=lw, label=label)

    def axvspan(self, x0, x1, color=None, alpha=None, label=None, **_):
        self._add("vspan", x0=_num(x0), x1=_num(x1), color=color, alpha=alpha,
                  label=label)

    def plot(self, x, y, color=None, lw=None, ls=None, label=None, **_):
        self._add("line", x=_nums(x), y=_nums(y), color=color, lw=lw, ls=ls,
                  label=label)

    def scatter(self, x, y, color=None, s=None, label=None, zorder=None, **_):
        self._add("points", x=_nums(np.atleast_1d(x)), y=_nums(np.atleast_1d(y)),
                  color=color, size=s, label=label)

    def annotate(self, text, xy, xytext=None, arrowprops=None, **_):
        props = arrowprops or {}
        self._add("arrow", x0=_num(xytext[0]) if xytext is not None else None,
                  y0=_num(xytext[1]) if xytext is not None else None,
                  x1=_num(xy[0]), y1=_num(xy[1]), color=props.get("color"),
                  style=props.get("arrowstyle"), text=text or None)

    def fill_between(self, x, y1, y2, alpha=None, color=None, label=None, **_):
        n = len(np.atleast_1d(x))
        lo = np.broadcast_to(np.asarray(y1, dtype=float), (n,))
        hi = np.broadcast_to(np.asarray(y2, dtype=float), (n,))
        self._add("fill", x=_nums(x), y0=_nums(lo), y1=_nums(hi), alpha=alpha,
                  color=color, label=label)

    def text(self, x, y, s, transform=None, color=None, fontsize=None,
             va=None, ha=None, bbox=None, **_):
        self._add("text", x=_num(x), y=_num(y), text=str(s),
                  frame="axes" if transform == AXES_FRACTION else "data",
                  color=color, size=fontsize, va=va, ha=ha, boxed=bool(bbox))

    def __getattr__(self, name):
        raise AttributeError(
            f"RecordingAxes has no '{name}': overlays.py now draws with a call "
            "the browser edition does not record. Add it here.")


def record_twitch(host, i) -> list:
    """The twitch view's overlays for trial *i* (computes its metrics)."""
    ax = RecordingAxes()
    host.render_twitch_overlays(ax, i)
    return ax.items


def record_mvc(host, i, va_pct=np.nan, flag='', plateau_warn='') -> list:
    """The MVC view's overlays for trial *i*."""
    ax = RecordingAxes()
    host.render_mvc_overlays(ax, i, va_pct=va_pct, flag=flag,
                             plateau_warn=plateau_warn)
    return ax.items
