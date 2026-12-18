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
import numpy as np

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

#: Default for the "Auto-place markers" toggle. Exposed in Settings.
AUTO_PLACE_DEFAULT = True

#: Fraction of the plateau (above rest) at which the MVC is deemed to start
#: and end, for provisional MVC marks only.
MVC_EDGE_FRACTION = 0.05

#: How far either side of the stimulus to look for those crossings (s).
#: Bounded so a recording that never returns to rest cannot be walked end
#: to end looking for one.
MVC_SEARCH_S = 20.0

#: Longest plausible MVC. A provisional span longer than this is refused
#: rather than placed, because a mark that wrong invites acceptance without
#: inspection. Raise it if the protocol uses sustained contractions.
MVC_MAX_DURATION_S = 10.0

#: How long the torque must stay above threshold for a superimposed twitch
#: onset to count. Guards against a single noisy sample on the MVC plateau
#: firing the mark early.
TWITCH_MIN_RUN_S = 0.005

#: How far the pre-stimulus trend is extrapolated before being held flat.
#: The slope is fitted over 50 ms, so trusting it much further than this is
#: trusting it beyond the data.
TWITCH_TREND_HOLD_S = 0.060


class InspectorInteractionMixin:
    """Mixed into TwitchInspectorWindow. Owns nothing the inspector needs."""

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
        self._autoplaced = set()       # trials already offered provisional marks
        # (trial_idx, dict_name) not yet confirmed; a restored session's own.
        self.provisional = set(getattr(self, "_restored_provisional", ()))
        self.auto_place_enabled = AUTO_PLACE_DEFAULT

        self.canvas.mpl_connect('button_press_event', self._on_press)
        self.canvas.mpl_connect('motion_notify_event', self._on_motion)
        self.canvas.mpl_connect('button_release_event', self._on_release)
        self.canvas.mpl_connect('button_press_event', self._click)
        self.canvas.mpl_connect('scroll_event', self._on_scroll)
        self._active_mark = None       # dict name of the marker keys move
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


    # ── Automatic provisional marks ──────────────────────────────────────────

    def _mark_provisional(self, i, *names):
        for n in names:
            self.provisional.add((i, n))

    def _confirm(self, i, name):
        self.provisional.discard((i, name))
        self._active_mark = name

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

    def _view_marks(self):
        return ("mvc_onsets", "mvc_offsets") if self.view_mvc else ("onsets", "offsets")

    def active_mark(self):
        """The marker the nudge keys move in this view, or None."""
        names = self._view_marks()
        placed = [n for n in names if self.idx in getattr(self, n)]
        if self._active_mark in placed:
            return self._active_mark
        return placed[0] if placed else None

    def swap_active_mark(self):
        names = self._view_marks()
        cur = self.active_mark()
        other = names[1] if cur == names[0] else names[0]
        if self.idx in getattr(self, other):
            self._active_mark = other
            self._draw(preserve=True)

    def nudge(self, samples):
        """Move the active marker by whole samples. An onset is not moved
        onto or past its offset (nor the reverse); the view follows a marker
        that would leave it."""
        name = self.active_mark()
        if name is None:
            return
        marks = getattr(self, name)
        new = float(marks[self.idx]) + samples / self.fs
        onn, off = self._view_marks()
        if name == onn and self.idx in getattr(self, off) and new >= getattr(self, off)[self.idx]:
            return
        if name == off and self.idx in getattr(self, onn) and new <= getattr(self, onn)[self.idx]:
            return
        marks[self.idx] = new
        self._confirm(self.idx, name)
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

    @property
    def levels(self):
        """Rest and range of the current torque signal (levels.SignalLevels),
        rebuilt whenever the signal object changes (filter, channel switch)."""
        cache = getattr(self, "_levels_cache", None)
        if cache is None or cache[0] is not self.sig:
            from .levels import SignalLevels
            cache = (self.sig, SignalLevels(self.sig, self.fs))
            self._levels_cache = cache
        return cache[1]

    def stim_index(self, i) -> int:
        """Sample index of stimulus *i* in the torque signal."""
        return int(self.stim_on_signal_clock(i) * self.fs)

    def on_contraction(self, i) -> bool:
        """Did stimulus *i* land on a voluntary contraction? (levels.py)"""
        return self.levels.on_contraction(self.stim_index(i))

    def _maybe_autoplace(self, i):
        """Place provisional marks for trial *i*, once, on first arrival.

        Tried once per trial. A detector that failed will fail again on the
        same samples, and re-running it on every redraw would fight the
        analyst who has just deleted a mark on purpose.
        """
        if not getattr(self, "auto_place_enabled", True):
            return
        if i in self._autoplaced:
            return
        self._autoplaced.add(i)

        if self.on_contraction(i):
            self._autoplace_superimposed(i)
        else:
            if i not in self.onsets and i not in self.offsets:
                if self._auto_detect_twitch(i):
                    self._mark_provisional(i, "onsets", "offsets")

    def _autoplace_superimposed(self, i):
        """Provisional marks for a twitch riding on an MVC.

        The resting-twitch detector refuses this case, and rightly: it looks
        for a departure from a quiet baseline, and here the baseline is a
        voluntary contraction that is itself moving. So the plateau just
        before the stimulus is used as the reference instead.

        The MVC marks are found by walking outward from the stimulus to
        where torque crosses a fraction of the plateau, which is what the
        eye does and is good enough for a starting position.
        """
        fs = self.fs
        sig = self.sig
        i_s = int(self.stim_on_signal_clock(i) * fs)
        n = len(sig)

        w = int(0.050 * fs)
        plateau = float(sig[max(0, i_s - w):i_s].mean())
        if self.levels.above_rest(i_s, w / fs) <= 0:
            return

        # ── Twitch onset/offset on the plateau ───────────────────────────────
        if i not in self.onsets and i not in self.offsets:
            seg_end = min(n, i_s + int(0.300 * fs))
            seg = sig[i_s:seg_end]
            if seg.size > 5:
                # Detect departure from the ONGOING TREND, not from a flat
                # level.
                #
                # A "plateau" is rarely flat: measured on real data the
                # torque was still ramping at ~14 Nm/s in the 50 ms before
                # the stimulus. Comparing against the window MEAN then
                # crossed the threshold at +6 ms from the ramp alone, and
                # the standard deviation of a ramp is its slope rather than
                # its noise, which made the threshold far too tight.
                #
                # Fitting a line and extrapolating it forward gave onsets
                # within a couple of ms of the ones an analyst kept, on the
                # trials where the flat method was 33 to 40 ms early.
                pre = sig[max(0, i_s - w):i_s]
                t_pre = np.arange(-len(pre), 0) / fs
                try:
                    slope, intercept = np.polyfit(t_pre, pre, 1)
                    resid_sd = float((pre - (slope * t_pre + intercept)).std())
                except Exception:
                    slope, intercept = 0.0, plateau
                    resid_sd = float(pre.std()) if pre.size else 0.0

                t_seg = np.arange(len(seg)) / fs
                # The slope is fitted over 50 ms; extrapolating it across
                # the full 300 ms search window trusts it six times further
                # than the data supports. Measured against kept onsets that
                # produced a 230 ms error on one trial. Holding the trend
                # flat after TWITCH_TREND_HOLD_S kept the accuracy and
                # bounded the worst case to 50 ms.
                t_cap = np.minimum(t_seg, TWITCH_TREND_HOLD_S)
                trend = slope * t_cap + intercept
                margin = max(3.0 * resid_sd, self.levels.noise_floor(i_s))

                above = seg > (trend + margin)
                min_run = max(1, int(TWITCH_MIN_RUN_S * fs))
                c = np.cumsum(above)
                run = c - np.maximum.accumulate(c * (~above))
                hits = np.where(run >= min_run)[0]
                if not hits.size:
                    # Nothing rose convincingly above the trend. Previously
                    # this fell back to a fixed 15 ms, which is a guess
                    # wearing the same dotted line as a real detection.
                    # Placing nothing is honest and visible.
                    return
                on_rel = max(0, int(hits[0]) - min_run + 1)
                pk_rel = int(np.argmax(seg - trend))
                if pk_rel <= on_rel:
                    pk_rel = min(len(seg) - 1, on_rel + int(0.050 * fs))
                # Return to the trend, for the same reason: on a ramping
                # contraction the torque never comes back to the flat
                # pre-stimulus mean, so a flat comparison would push the
                # offset to the end of the search window.
                back = np.where(seg[pk_rel:] <= trend[pk_rel:])[0]
                off_rel = (pk_rel + int(back[0])) if back.size else len(seg) - 1
                on_t = (i_s + on_rel) / fs
                off_t = (i_s + off_rel) / fs
                if off_t - on_t >= 0.020:
                    self.onsets[i] = on_t
                    self.offsets[i] = off_t
                    self._mark_provisional(i, "onsets", "offsets")

        # ── MVC onset / offset ───────────────────────────────────────────────
        # Crossing a fraction of the plateau, searched outward from the
        # stimulus. Bounded so a file with no return to rest cannot walk the
        # whole recording.
        if i not in self.mvc_onsets or i not in self.mvc_offsets:
            span = int(MVC_SEARCH_S * fs)
            lo = max(0, i_s - span)
            hi = min(n, i_s + span)

            # Resting level taken LOCALLY, from the search window either
            # side of this trial, not from the start of the recording.
            #
            # A recording drifts. Measured on real data the first two
            # seconds of one file sat at -4.3 Nm while the baseline around
            # a trial ten minutes later was +2.5 Nm. Deriving the crossing
            # from the global figure put it at 0.9 Nm, BELOW the local
            # resting level, so walking back from the stimulus never
            # crossed it until some unrelated dip eight seconds earlier,
            # and the onset mark landed off screen.
            #
            # A low percentile rather than a median or mean, because most
            # of the window is rest but the contraction in the middle of it
            # would drag both of those upward.
            around = np.concatenate([sig[lo:i_s], sig[i_s:hi]])
            rest = (float(np.percentile(around, 10)) if around.size
                    else 0.0)
            cross = rest + MVC_EDGE_FRACTION * (plateau - rest)
            if cross <= rest:
                return

            # Both edges are found first and committed only if the span
            # between them is plausible.
            #
            # On real data one trial produced a 24 s "MVC" because torque
            # never returned below the crossing near the contraction. A
            # provisional mark that wrong is worse than none: it is a
            # starting position the analyst may accept without looking,
            # whereas an absent mark is obvious. So an implausible span is
            # refused and left to a person.
            cand_on = cand_off = None
            if i not in self.mvc_onsets:
                pre = sig[lo:i_s]
                below = np.where(pre <= cross)[0]
                if below.size:
                    cand_on = (lo + int(below[-1])) / fs
            if i not in self.mvc_offsets:
                post = sig[i_s:hi]
                below = np.where(post <= cross)[0]
                if below.size:
                    cand_off = (i_s + int(below[0])) / fs

            on_ref = cand_on if cand_on is not None else self.mvc_onsets.get(i)
            off_ref = (cand_off if cand_off is not None
                       else self.mvc_offsets.get(i))
            if (on_ref is not None and off_ref is not None
                    and (off_ref - on_ref) > MVC_MAX_DURATION_S):
                return

            if cand_on is not None:
                self.mvc_onsets[i] = cand_on
                self._mark_provisional(i, "mvc_onsets")
            if cand_off is not None:
                self.mvc_offsets[i] = cand_off
                self._mark_provisional(i, "mvc_offsets")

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

        getattr(self, name)[i] = float(ev.xdata)
        self._confirm(i, name)

        # An onset dragged past its offset is a slip, not an instruction.
        pair = {"onsets": "offsets", "offsets": "onsets",
                "mvc_onsets": "mvc_offsets", "mvc_offsets": "mvc_onsets"}[name]
        other = getattr(self, pair, {}).get(i)
        if other is not None:
            on_name = name if name.endswith("onsets") else pair
            off_name = pair if name.endswith("onsets") else name
            if getattr(self, off_name)[i] <= getattr(self, on_name)[i]:
                getattr(self, off_name)[i] = getattr(self, on_name)[i] + 0.010

        self._draw(preserve=True)
