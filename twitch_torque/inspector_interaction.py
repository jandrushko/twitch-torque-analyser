"""
twitch_torque.inspector_interaction
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Keyboard navigation and draggable, auto-placed markers for the inspector.

Two things, both aimed at the same cost: a study is a few hundred trials and
every one of them currently needs the mouse to travel to a button and back.

1. Left/Right arrows step through trials.

2. Each trial gets PROVISIONAL marks placed automatically on arrival. They
   are drawn dotted to say so. Dragging one, or left/right clicking as
   before, confirms it and it becomes solid. Nothing is auto-confirmed:
   a provisional mark is a starting position, not an answer, and the
   distinction is visible at a glance rather than recorded somewhere the
   analyst has to go and look.

3. Fine placement: the mouse wheel zooms the working view in time around
   the pointer (Shift + wheel zooms the torque axis); Shift+Left/Right
   nudges the active marker by one sample (Ctrl+Shift by ten), and Tab
   swaps which marker is active. The active marker is the one last placed,
   dragged or nudged, and is drawn thicker.

Dragging is deliberately additive. The existing left-click-sets-onset and
right-click-sets-offset still work exactly as they did; a press only becomes
a drag when it lands within DRAG_TOL_PX of a marker that is already there.
"""

from __future__ import annotations

#: How close (screen pixels) a press must be to grab a marker rather than
#: place one. Generous enough to hit without aiming, tight enough that a
#: deliberate click a little way off still places a new mark.
DRAG_TOL_PX = 8

#: Marker line labels, as set by the render helpers, mapped to the dict on
#: the inspector that stores them.
_TWITCH_KEYS = {"Onset": "onsets", "Offset": "offsets"}
_MVC_KEYS = {"MVC Onset": "mvc_onsets", "MVC Offset": "mvc_offsets"}

#: Each wheel notch zooms the working view in (or out) by this factor.
SCROLL_ZOOM = 0.8

#: Ctrl+Shift+arrow moves the active marker this many samples.
NUDGE_BIG = 10

#: Widgets that legitimately want the arrow keys for themselves.
_TEXT_WIDGETS = ("entry", "text", "spinbox", "combobox", "listbox")


class InspectorInteractionMixin:
    """Mixed into TwitchInspectorWindow: mouse and keyboard only. The
    decisions they make are the model's (inspector_model.MarkLogicMixin)."""

    # ── Setup ────────────────────────────────────────────────────────────────

    def _install_interaction(self):
        """Wire events. Called instead of the bare mpl_connect for _click.

        ORDER MATTERS. Our press handler must run BEFORE _click so that a
        press which grabs a marker can stop _click from also placing one at
        the same spot. matplotlib dispatches callbacks in connection order,
        so ours is connected first.
        """
        self._drag = None              # (dict_name, trial_idx) while dragging
        self._drag_line = None

        self.canvas.mpl_connect('button_press_event', self._on_press)
        self.canvas.mpl_connect('motion_notify_event', self._on_motion)
        self.canvas.mpl_connect('button_release_event', self._on_release)
        self.canvas.mpl_connect('button_press_event', self._click)
        self.canvas.mpl_connect('scroll_event', self._on_scroll)
        self._last_scroll = 0.0

        self._bind_arrow_keys()

    def _bind_arrow_keys(self):
        """Left/Right step trials.

        Bound on the inspector window rather than globally, and refused when
        the focus is in a text widget, because the joint-angle box needs the
        arrows to move the caret. Clicking the plot takes focus back.
        """
        def _guard(fn):
            def _handler(event=None):
                w = self.window.focus_get()
                try:
                    cls = w.winfo_class().lower() if w is not None else ""
                except Exception:
                    cls = ""
                if any(t in cls for t in _TEXT_WIDGETS):
                    return None
                fn()
                return "break"
            return _handler

        self.window.bind("<Left>",  _guard(self._back))
        self.window.bind("<Right>", _guard(self._next))
        self.window.bind("<Prior>", _guard(self._back))   # PageUp
        self.window.bind("<Next>",  _guard(self._next))   # PageDown
        # More specific than <Left>/<Right>, so Tk picks these when Shift is
        # down and the trial does not change.
        self.window.bind("<Shift-Left>",  _guard(lambda: self.nudge(-1)))
        self.window.bind("<Shift-Right>", _guard(lambda: self.nudge(+1)))
        self.window.bind("<Control-Shift-Left>",  _guard(lambda: self.nudge(-NUDGE_BIG)))
        self.window.bind("<Control-Shift-Right>", _guard(lambda: self.nudge(+NUDGE_BIG)))
        self.window.bind("<Tab>", _guard(self.swap_active_mark))

        # A click on the plot should return focus to the window so the arrows
        # keep working after the analyst has typed a joint angle.
        try:
            self.canvas.get_tk_widget().bind(
                "<Button-1>", lambda _e: self.window.focus_set(), add="+")
        except Exception:
            pass


    # ── Fine placement: wheel zoom, keyboard nudge ───────────────────────────

    def _on_scroll(self, ev):
        """Zoom the working view about the pointer: time, or torque with
        Shift. Each burst of scrolling is one step for the toolbar's Back."""
        if ev.inaxes is not self.ax or ev.xdata is None:
            return
        import time
        now = time.monotonic()
        if now - self._last_scroll > 1.0 and getattr(self, "toolbar", None):
            self.toolbar.push_current()
        self._last_scroll = now
        f = SCROLL_ZOOM if ev.button == "up" else 1.0 / SCROLL_ZOOM
        if ev.key == "shift":
            lo, hi = self.ax.get_ylim()
            c = ev.ydata
            self.ax.set_ylim(c - (c - lo) * f, c + (hi - c) * f)
        else:
            lo, hi = self.ax.get_xlim()
            c = ev.xdata
            # No narrower than 20 samples: past that there is nothing to see.
            if f < 1 and (hi - lo) * f < 20.0 / self.fs:
                return
            self.ax.set_xlim(c - (c - lo) * f, c + (hi - c) * f)
        self.canvas.draw_idle()


    def swap_active_mark(self):
        if self.swap_active():
            self._draw(preserve=True)

    def nudge(self, samples):
        """Move the active marker by whole samples. An onset is not moved
        onto or past its offset (nor the reverse); the view follows a marker
        that would leave it."""
        new = self.nudge_mark(samples)
        if new is None:
            return
        lo, hi = self.ax.get_xlim()
        if not lo <= new <= hi:
            shift = new - (hi if new > hi else lo)
            self.ax.set_xlim(lo + shift, hi + shift)
        self._draw(preserve=True)

    def _highlight_active(self):
        """Draw the active marker thicker, so it is clear what keys move."""
        ln = self._marker_lines().get(self.active_mark())
        if ln is not None:
            ln.set_linewidth(ln.get_linewidth() * 2.0)


    # ── Dragging ─────────────────────────────────────────────────────────────

    def _marker_lines(self):
        """{dict_name: Line2D} for the markers currently drawn."""
        keys = _MVC_KEYS if self.view_mvc else _TWITCH_KEYS
        out = {}
        for ln in self.ax.lines:
            name = keys.get(ln.get_label())
            if name is not None:
                out[name] = ln
        return out

    def _grab(self, ev):
        """Which marker, if any, this press should pick up."""
        if ev.inaxes is not self.ax or ev.x is None:
            return None
        # Never steal the press while the toolbar owns the mouse.
        if getattr(self.toolbar, "mode", ""):
            return None

        keys = _MVC_KEYS if self.view_mvc else _TWITCH_KEYS
        best, best_px = None, DRAG_TOL_PX + 1
        for name in keys.values():
            val = getattr(self, name, {}).get(self.idx)
            if val is None:
                continue
            px = self.ax.transData.transform((float(val), 0.0))[0]
            d = abs(px - ev.x)
            if d < best_px:
                best, best_px = name, d
        return best


    def _on_press(self, ev):
        """Start a drag if the press landed on a marker.

        Runs before _click. Setting self._drag is what tells _click to stand
        down, so a press that grabs does not also place.
        """
        self._drag = None
        self._drag_line = None
        if ev.button not in (1, 3):
            return
        name = self._grab(ev)
        if name is None:
            return
        self._drag = (name, self.idx)
        self._drag_line = self._marker_lines().get(name)

    def _on_motion(self, ev):
        """Move the grabbed line only, not the whole figure.

        A full _draw() per motion event would re-plot several thousand
        samples and recompute the metrics, tens of times a second. Only the
        line's x data changes here; everything downstream is recomputed once,
        on release.
        """
        if self._drag is None or ev.xdata is None:
            return
        if ev.inaxes is not self.ax:
            return
        if self._drag_line is not None:
            self._drag_line.set_xdata([ev.xdata, ev.xdata])
            self.canvas.draw_idle()

    def _on_release(self, ev):
        """Commit the drag: store the value, confirm the mark, redraw fully."""
        if self._drag is None:
            return
        name, i = self._drag
        self._drag = None
        self._drag_line = None

        if ev.xdata is None or ev.inaxes is not self.ax:
            self._draw(preserve=True)        # dragged off-axes: put it back
            return

        # Stored and confirmed by the model, with its slip rule (an onset
        # dragged past its offset keeps the offset 10 ms after it).
        self.move_mark(name, float(ev.xdata), i)
        self._draw(preserve=True)
