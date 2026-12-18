"""
Headless tests for the inspector interaction mixin.

No Tk window: the mixin is exercised against a stub carrying only the
attributes it touches, which is the same trick reprocess_runner uses.

Run:  python test_inspector_interaction.py
"""
import numpy as np
from twitch_torque.overlays import OverlayMixin
from twitch_torque.inspector_interaction import (
    InspectorInteractionMixin, DRAG_TOL_PX)
from twitch_torque.inspector_model import MarkLogicMixin

FS = 1000.0
N = int(FS * 40)

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')


class FakeAx:
    """Stands in for the matplotlib Axes: only transData.transform is used."""
    def __init__(self, t0=0.0, px_per_s=100.0):
        self.lines = []
        self._t0, self._k = t0, px_per_s

    class _T:
        def __init__(self, outer): self.o = outer
        def transform(self, pt):
            return ((pt[0] - self.o._t0) * self.o._k, 0.0)

    @property
    def transData(self):
        return FakeAx._T(self)


class FakeEvent:
    def __init__(self, x=None, xdata=None, inaxes=None, button=1):
        self.x, self.xdata, self.inaxes, self.button = x, xdata, inaxes, button


class Stub(InspectorInteractionMixin, MarkLogicMixin, OverlayMixin):
    def __init__(self, sig, times):
        self.sig, self.fs, self.times = sig, FS, times
        self.idx = 0
        self.view_mvc = False
        self.onsets, self.offsets = {}, {}
        self.mvc_onsets, self.mvc_offsets = {}, {}
        self.ax = FakeAx()
        self.toolbar = type("TB", (), {"mode": ""})()
        self.canvas = type("C", (), {"draw_idle": lambda self: None})()
        self._drag = None
        self._drag_line = None
        self._autoplaced = set()
        self.provisional = set()
        self.auto_place_enabled = True
        self._active_mark = None
        self.drawn = 0

    def _draw(self, preserve=False):
        self.drawn += 1

    def _auto_detect_twitch(self, i):
        # Stand-in for the real detector: a plausible resting-twitch result.
        self.onsets[i] = self.times[i] + 0.02
        self.offsets[i] = self.times[i] + 0.40
        return True


# ── Signal: MVC 5-12 s at 100 Nm with a superimposed twitch at 8.5 s,
#    plus a resting twitch at 17 s.
sig = np.zeros(N)
i0, i1, r = int(5 * FS), int(12 * FS), int(0.5 * FS)
sig[i0:i0 + r] += np.linspace(0, 100, r)
sig[i0 + r:i1 - r] += 100
sig[i1 - r:i1] += np.linspace(100, 0, r)


def twitch(amp, tau=0.05):
    tt = np.arange(0, int(0.6 * FS)) / FS
    return amp * (tt / tau) * np.exp(1 - tt / tau)


for t0, amp in ((8.5, 5.0), (17.0, 25.0)):
    k = int((t0 + 0.02) * FS)
    w = twitch(amp)
    sig[k:k + len(w)] += w

times = np.array([8.5, 17.0])

# ── Auto-placement: superimposed trial ───────────────────────────────────────
s = Stub(sig, times)
s.idx = 0
s._maybe_autoplace(0)
check('superimposed: onset placed', 0 in s.onsets, True)
check('superimposed: offset placed', 0 in s.offsets, True)
check('superimposed: MVC onset placed', 0 in s.mvc_onsets, True)
check('superimposed: MVC offset placed', 0 in s.mvc_offsets, True)
check('all four are provisional',
      all(s.is_provisional(0, k) for k in
          ('onsets', 'offsets', 'mvc_onsets', 'mvc_offsets')), True)

if 0 in s.mvc_onsets:
    check('MVC onset near the true 5.0 s',
          abs(s.mvc_onsets[0] - 5.0) < 0.6, True)
if 0 in s.mvc_offsets:
    check('MVC offset near the true 12.0 s',
          abs(s.mvc_offsets[0] - 12.0) < 0.6, True)
if 0 in s.onsets:
    check('twitch onset just after the stim',
          0.0 < s.onsets[0] - 8.5 < 0.08, True)

# Placed once only: a second call must not overwrite an edited mark.
s.onsets[0] = 8.60
s._maybe_autoplace(0)
check('autoplace runs once per trial', s.onsets[0], 8.60)

# ── Auto-placement: resting trial uses the existing detector ─────────────────
s.idx = 1
s._maybe_autoplace(1)
check('resting: marks placed', (1 in s.onsets and 1 in s.offsets), True)
check('resting: provisional', s.is_provisional(1, 'onsets'), True)


# ── Grab detection ───────────────────────────────────────────────────────────
g = Stub(sig, times)
g.idx = 0
g.onsets[0] = 8.52
g.offsets[0] = 8.90
# FakeAx: 100 px per second, origin at t=0. Onset sits at 852 px.
check('press on the onset grabs it',
      g._grab(FakeEvent(x=852, inaxes=g.ax)), 'onsets')
check('press just inside tolerance grabs',
      g._grab(FakeEvent(x=852 + DRAG_TOL_PX - 1, inaxes=g.ax)), 'onsets')
check('press beyond tolerance grabs nothing',
      g._grab(FakeEvent(x=852 + DRAG_TOL_PX + 5, inaxes=g.ax)), None)
check('nearest of two wins',
      g._grab(FakeEvent(x=890, inaxes=g.ax)), 'offsets')
check('press outside the axes grabs nothing',
      g._grab(FakeEvent(x=852, inaxes=None)), None)

# The toolbar owning the mouse must veto the grab, or panning would drag marks.
g.toolbar.mode = 'pan/zoom'
check('toolbar mode vetoes the grab',
      g._grab(FakeEvent(x=852, inaxes=g.ax)), None)
g.toolbar.mode = ''

# ── Drag commit ──────────────────────────────────────────────────────────────
g._on_press(FakeEvent(x=852, inaxes=g.ax, button=1))
check('press starts a drag', g._drag, ('onsets', 0))
g._on_release(FakeEvent(x=860, xdata=8.60, inaxes=g.ax, button=1))
check('release stores the new value', round(g.onsets[0], 4), 8.60)
check('release clears the drag', g._drag, None)
check('drag confirms the mark', g.is_provisional(0, 'onsets'), False)
check('release redraws once', g.drawn, 1)

# Dragging an onset past its offset is a slip, not an instruction.
g.onsets[0], g.offsets[0] = 8.52, 8.90
g._on_press(FakeEvent(x=852, inaxes=g.ax, button=1))
g._on_release(FakeEvent(x=950, xdata=9.50, inaxes=g.ax, button=1))
check('offset pushed past a dragged onset', g.offsets[0] > g.onsets[0], True)

# Released off the axes: nothing is stored, the mark returns to where it was.
g.onsets[0] = 8.52
g._on_press(FakeEvent(x=852, inaxes=g.ax, button=1))
g._on_release(FakeEvent(x=None, xdata=None, inaxes=None, button=1))
check('off-axes release leaves the value alone', g.onsets[0], 8.52)
check('off-axes release clears the drag', g._drag, None)

# ── MVC view targets the MVC marks, not the twitch ones ──────────────────────
m = Stub(sig, times)
m.view_mvc = True
m.mvc_onsets[0], m.mvc_offsets[0] = 5.0, 12.0
m.onsets[0] = 8.52
check('MVC view grabs the MVC onset',
      m._grab(FakeEvent(x=500, inaxes=m.ax)), 'mvc_onsets')
check('MVC view ignores the twitch onset',
      m._grab(FakeEvent(x=852, inaxes=m.ax)), None)

# ── Local baseline, not the start of the recording ───────────────────────
# A recording drifts. Taking the resting level from the first seconds of
# the file put the crossing BELOW the local baseline on real data, so the
# walk back from the stimulus overshot by 8 s and the onset landed off
# screen. The reference must come from around the trial, which means the
# drifted file start has to be OUTSIDE the search window to be a fair test.
def late_trial_signal(hold_until=44.0):
    """Rest at 0, a drifted file start, one MVC at 37-`hold_until` s.

    Its own length, because the shared 40 s signal is too short to put the
    drifted start outside the 20 s search window around a late trial.
    """
    n = int(70 * FS)
    s = np.zeros(n)
    s[:int(3 * FS)] -= 40.0                      # file starts 40 Nm low
    a, b, r = int(37 * FS), int(hold_until * FS), int(0.5 * FS)
    s[a:a + r] += np.linspace(0, 100, r)
    s[a + r:b - r] += 100
    s[b - r:b] += np.linspace(100, 0, r)
    k = int(40.02 * FS)
    w = twitch(5.0)
    s[k:k + len(w)] += w
    return s


late = Stub(late_trial_signal(), np.array([40.0]))
late.idx = 0
late._maybe_autoplace(0)
check('local baseline ignores a drifting file start',
      0 in late.mvc_onsets and abs(late.mvc_onsets[0] - 37.0) < 0.6, True)
check('and finds the offset', 
      0 in late.mvc_offsets and abs(late.mvc_offsets[0] - 44.0) < 0.6, True)

# ── An implausible span is refused, not placed ───────────────────────────
# Torque that stays up long after the stimulus used to yield a 24 s "MVC"
# on real data. A mark that wrong invites acceptance without inspection,
# so BOTH edges are withheld rather than one plausible and one absurd.
long_hold = Stub(late_trial_signal(hold_until=56.0), np.array([40.0]))
long_hold.idx = 0
long_hold._maybe_autoplace(0)
check('over-long MVC span places no onset', 0 in long_hold.mvc_onsets, False)
check('over-long MVC span places no offset', 0 in long_hold.mvc_offsets, False)

# ── Twitch onset on a RAMPING contraction ────────────────────────────────
# A "plateau" is rarely flat. Comparing against the pre-stimulus mean let
# the ramp itself cross the threshold, putting the onset 33-40 ms early on
# real data. Detection is against the extrapolated trend instead.
def ramping_signal(slope_nm_s=14.0):
    """MVC that is still rising at the stimulus, twitch at 8.52 s."""
    s = np.zeros(N)
    a, b, r = int(5 * FS), int(12 * FS), int(0.5 * FS)
    s[a:a + r] += np.linspace(0, 100, r)
    s[a + r:b - r] += 100
    s[b - r:b] += np.linspace(100, 0, r)
    # Superimpose a steady rise across the hold.
    hold = slice(a + r, b - r)
    s[hold] += np.arange(b - r - (a + r)) / FS * slope_nm_s
    k = int(8.55 * FS)
    wv = twitch(6.0)
    s[k:k + len(wv)] += wv
    return s


ramp = Stub(ramping_signal(), np.array([8.5]))
ramp.idx = 0
ramp._maybe_autoplace(0)
if 0 not in ramp.onsets:
    fails.append('ramping trial: no onset placed at all')
else:
    emd_ms = (ramp.onsets[0] - 8.5) * 1000
    check('ramp does not trigger the onset early (EMD >= 20 ms)',
          emd_ms >= 20, True)
    check('and the onset is not absurdly late (EMD <= 120 ms)',
          emd_ms <= 120, True)

# ── Nothing detected means nothing placed ────────────────────────────────
# A fixed fallback would be a guess wearing the same dotted line as a real
# detection.
flat_mvc = Stub(np.zeros(N), np.array([8.5]))
flat_mvc.sig[int(5 * FS):int(12 * FS)] = 100.0     # MVC, but no twitch
flat_mvc.idx = 0
flat_mvc._maybe_autoplace(0)
check('no twitch means no onset', 0 in flat_mvc.onsets, False)
check('no twitch means no offset', 0 in flat_mvc.offsets, False)

print('ALL CHECKS PASSED' if not fails
      else 'FAILURES:\n  ' + '\n  '.join(fails))

if fails and __name__ == '__main__':
    raise SystemExit(1)
