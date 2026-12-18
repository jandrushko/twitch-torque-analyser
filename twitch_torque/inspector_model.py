"""
twitch_torque.inspector_model
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The inspector without a window: every decision the analyst makes about a
recording (marks, invalid trials, joint angles), the automatic provisional
marks, and the session format they are saved in.

The desktop inspector (inspector.py) draws this model with Tk; the browser
edition draws the same model in a web page. Both therefore place the same
provisional marks, judge "on a contraction" the same way and save the same
session JSON, because there is one copy of each rule.

Nothing here imports Tk.
"""

from __future__ import annotations
import numpy as np

from . import angles as A
from .metrics import calc_metrics
from .overlays import OverlayMixin

DEFAULT_JOINT_ANGLE  = '80deg'
DEFAULT_JOINT_ANGLES = ['80deg', '30deg']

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

class MarkLogicMixin:
    """Provisional marks and the levels they are judged against.

    Needs from its host: sig, fs, times, chan_t0, idx, view_mvc, onsets,
    offsets, mvc_onsets, mvc_offsets, provisional, _autoplaced,
    auto_place_enabled and _active_mark (see InspectorModel)."""

    def _mark_provisional(self, i, *names):
        for n in names:
            self.provisional.add((i, n))

    def _confirm(self, i, name):
        self.provisional.discard((i, name))
        self._active_mark = name

    def _view_marks(self):
        return ("mvc_onsets", "mvc_offsets") if self.view_mvc else ("onsets", "offsets")

    def active_mark(self):
        """The marker the nudge keys move in this view, or None."""
        names = self._view_marks()
        placed = [n for n in names if self.idx in getattr(self, n)]
        if self._active_mark in placed:
            return self._active_mark
        return placed[0] if placed else None

    # ── Placing marks ─────────────────────────────────────────────────────────

    def place_mark(self, which, x):
        """A click at time *x*: *which* is 'onset' (left button) or 'offset'
        (right button), in whichever view is showing. Placing both MVC marks
        returns to the twitch view, ready for the superimposed twitch's own
        marks. Returns True when the view changed."""
        i = self.idx
        if self.view_mvc:
            name = 'mvc_onsets' if which == 'onset' else 'mvc_offsets'
            getattr(self, name)[i] = x
            self._confirm(i, name)
            if i in self.mvc_onsets and i in self.mvc_offsets:
                self.view_mvc = False
                return True
            return False
        name = 'onsets' if which == 'onset' else 'offsets'
        getattr(self, name)[i] = x
        self._confirm(i, name)
        return False

    def move_mark(self, name, x, i=None):
        """A marker dragged to time *x*: mark *name* (a dict name) of trial
        *i* (default current), confirmed. An onset dragged past its offset is
        a slip, not an instruction: the offset is kept 10 ms after it."""
        i = self.idx if i is None else i
        getattr(self, name)[i] = float(x)
        self._confirm(i, name)
        pair = {"onsets": "offsets", "offsets": "onsets",
                "mvc_onsets": "mvc_offsets", "mvc_offsets": "mvc_onsets"}[name]
        other = getattr(self, pair, {}).get(i)
        if other is not None:
            on_name = name if name.endswith("onsets") else pair
            off_name = pair if name.endswith("onsets") else name
            if getattr(self, off_name)[i] <= getattr(self, on_name)[i]:
                getattr(self, off_name)[i] = getattr(self, on_name)[i] + 0.010

    def nudge_mark(self, samples):
        """Move the active marker by whole samples. An onset is not moved
        onto or past its offset (nor the reverse). Returns the new time, or
        None when nothing moved."""
        name = self.active_mark()
        if name is None:
            return None
        marks = getattr(self, name)
        new = float(marks[self.idx]) + samples / self.fs
        onn, off = self._view_marks()
        if name == onn and self.idx in getattr(self, off) and new >= getattr(self, off)[self.idx]:
            return None
        if name == off and self.idx in getattr(self, onn) and new <= getattr(self, onn)[self.idx]:
            return None
        marks[self.idx] = new
        self._confirm(self.idx, name)
        return new

    def swap_active(self) -> bool:
        """Make the other marker of this view the active one, if placed."""
        names = self._view_marks()
        cur = self.active_mark()
        other = names[1] if cur == names[0] else names[0]
        if self.idx in getattr(self, other):
            self._active_mark = other
            return True
        return False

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

    def _auto_detect_twitch(self, i: int | None = None) -> bool:
        """
        Auto-detect onset and offset for trial *i* (default: current trial).

        Uses numpy vectorised operations throughout — no Python sample loop.

        Returns False without modifying anything if the trial appears to be
        a superimposed twitch (levels.SignalLevels.on_contraction) — those
        require MVC onset/offset placement first.
        """
        if i is None:
            i = self.idx

        stim_t = self.stim_on_signal_clock(i)
        fs     = self.fs
        sig    = self.sig

        # Baseline: up to 500 ms before stim
        bl_end   = int(stim_t * fs)
        bl_start = max(0, bl_end - int(0.500 * fs))
        if bl_end <= bl_start:
            return False

        bl_seg    = sig[bl_start:bl_end]
        baseline  = float(bl_seg.mean())

        # On an MVC plateau this detector cannot work; the analyst places
        # MVC marks instead.
        if self.on_contraction(i):
            return False

        threshold = baseline + max(3.0 * float(bl_seg.std()),
                                   self.levels.noise_floor(bl_end))

        # Search window: stim → stim + 3 s
        s_start = bl_end
        s_end   = min(len(sig), bl_end + int(3.0 * fs))
        if s_end <= s_start:
            return False

        seg      = sig[s_start:s_end]
        above    = seg > threshold          # boolean array, no Python loop
        min_dur  = max(1, int(0.010 * fs))  # 10 ms

        # Find first run of min_dur consecutive True values using cumsum trick
        # cumsum resets at each False, so we look for first cumsum >= min_dur
        cumsum = np.cumsum(above)
        # Reset at each False by subtracting the cumsum at the last False
        reset  = np.maximum.accumulate(cumsum * (~above))
        run    = cumsum - reset
        hits   = np.where(run >= min_dur)[0]
        if len(hits) == 0:
            return False

        # The run started min_dur samples before the first hit
        onset_idx = int(hits[0]) - min_dur + 1
        onset_t   = (s_start + onset_idx) / fs

        # Peak within onset → onset + 2 s
        peak_end = min(len(seg), onset_idx + int(2.0 * fs))
        peak_rel = int(np.argmax(seg[onset_idx:peak_end])) + onset_idx

        # Offset: first sample after peak below threshold
        post_peak = above[peak_rel:]
        off_hits  = np.where(~post_peak)[0]
        offset_idx = (int(off_hits[0]) + peak_rel) if len(off_hits) else len(seg) - 1
        offset_t   = (s_start + offset_idx) / fs

        if offset_t <= onset_t or (offset_t - onset_t) < 0.020:
            return False

        self.onsets[i]  = onset_t
        self.offsets[i] = offset_t
        # Found by the detector, not by a person: unconfirmed until dragged
        # or clicked, like any auto-placed mark.
        self._mark_provisional(i, "onsets", "offsets")
        return True


class AnglesState:
    """Joint position before each stimulus, read from a position channel,
    and the grouping that suggests one joint-angle label per position."""

    #: Group positions confirmed in this run, [(center, label)], so the next
    #: file's suggestions start from the names just given. Positions in the
    #: channel's own units; only a suggestion, the analyst still confirms.
    _position_memory: list = []

    def _init_angles(self, saved_channel=None):
        names = list(self.channel_data.keys())
        if saved_channel is not None:
            ch = saved_channel if saved_channel in names else None
        else:
            ch = A.find_position_channel(names, exclude=(self.torque_channel,))
        self.angle_channel = ch
        self._compute_positions()

    def _compute_positions(self):
        self.joint_positions = {}
        self.position_groups = []
        ch = self.angle_channel
        if not ch or ch not in getattr(self, '_raw_channels', self.channel_data):
            return
        src = getattr(self, '_raw_channels', self.channel_data)
        fs = float(getattr(self.channel_data, 'fs', {}).get(ch, self.fs))
        t0 = float(getattr(self.channel_data, 't_start', {}).get(ch, 0.0))
        val, jit = A.positions_at(src[ch], fs, t0, self.times)
        self.joint_positions = {i: float(v) for i, v in enumerate(val) if np.isfinite(v)}
        self._position_jitter = jit
        self.position_groups = A.group_positions(val, jit)

    def angles_need_review(self) -> bool:
        """True unless every group already has one label of its own."""
        g = self.position_groups
        if len(g) < 2:
            return False
        if A.disagreements(g, self.joint_angles):
            return True
        labels = [self.joint_angles.get(x['members'][0]) for x in g]
        return len(set(labels)) != len(labels)

    def _suggestions(self, default):
        sug = A.suggest_labels(self.position_groups, self.joint_angles, default)
        used = {s for s in sug if s}
        mem = AnglesState._position_memory
        for k, g in enumerate(self.position_groups):
            if sug[k] or not mem:
                continue
            c, lab = min(mem, key=lambda m: abs(m[0] - g['center']))
            if lab not in used:
                sug[k] = lab
                used.add(lab)
        return sug

    def position_text(self, i) -> str:
        v = self.joint_positions.get(i)
        return '' if v is None else f' · pos {v:.2f}'

    def angle_dialog_info(self, default_label, known_labels) -> dict:
        """What the "Joint angle from position" dialog shows: one row per
        position group with its suggested name, trials labelled against
        their group, and the names offered."""
        groups = self.position_groups
        sug = self._suggestions(default_label)
        values = sorted(set(known_labels) | {s for s in sug if s}
                        | {lab for lab in self.joint_angles.values() if lab})
        n_all = len(self.times)
        rows = []
        for k, g in enumerate(groups):
            n = len(g['members'])
            lonely = n <= max(1, n_all // 20)
            rows.append(dict(
                n=n, center=float(g['center']), lo=float(g['lo']), hi=float(g['hi']),
                members=[int(m) for m in g['members']], suggestion=sug[k] or '',
                note=(f"only trial {', '.join(str(m + 1) for m in g['members'])}: "
                      'between positions? Check it.') if lonely else ''))
        return dict(channel=self.angle_channel or '', window_s=A.POSITION_WINDOW_S,
                    groups=rows, values=values,
                    disagreements=[[int(m), a or '', b] for m, a, b in
                                   A.disagreements(groups, self.joint_angles)])

    def apply_angle_names(self, names, allow_duplicates=False) -> bool:
        """Label every trial in each position group with its name (a blank
        name leaves that group alone). Two groups given the same name are
        refused unless *allow_duplicates*: the dialog asks once, and a
        second Apply merges them on purpose. Returns whether applied."""
        names = [str(n or '').strip() for n in names]
        given = [n for n in names if n]
        if len(set(given)) != len(given) and not allow_duplicates:
            return False
        for g, name in zip(self.position_groups, names):
            if not name:
                continue
            for m in g['members']:
                self.joint_angles[m] = name
            AnglesState._position_memory = [
                x for x in AnglesState._position_memory if x[1] != name
            ] + [(g['center'], name)]
        return True

    def set_angle_channel(self, ch):
        """Read positions from channel *ch* (None or '' for none)."""
        self.angle_channel = ch or None
        self._compute_positions()


class InspectorModel(MarkLogicMixin, AnglesState, OverlayMixin):
    """One recording under review, without a window.

    Parameters as for the desktop inspector: the analysed (flipped and
    filtered) torque *sig* at rate *fs*, stimulus *times* (s, event clock)
    and *codes*, the parsed *channel_data*, the *torque_channel* name, a
    saved *session_data* to restore, the unfiltered *sig_raw* and the
    *filter_settings* in force.
    """

    def __init__(self, sig, fs, times, codes, input_file="",
                 channel_data=None, torque_channel="", session_data=None,
                 sig_raw=None, filter_settings=None):
        self.sig           = sig
        self.fs            = fs
        self.times         = np.array(times)
        self.codes         = np.array(codes)
        self.input_file    = input_file
        # The model's OWN copy. It replaces the torque channel's entry
        # with the flipped, filtered signal (so the extra-channel panel shows
        # what is being analysed); writing that into the caller's dict would
        # make its "raw" data flipped and filtered too, and a second
        # inspector open would flip and filter it again.
        self.channel_data  = (channel_data.copy() if channel_data else {})
        # Untouched recorded signals, for switching the torque channel.
        self._raw_channels = (channel_data.copy() if channel_data else {})
        self.torque_channel = torque_channel
        # Polarity decision for the torque channel; the caller sets it after
        # construction, and a channel switch makes a new one.
        self.flipped = False

        # Raw (pre-filter) signal, kept so the filter can be re-applied live
        self.sig_raw         = sig_raw if sig_raw is not None else sig.copy()
        self.filter_settings: dict = filter_settings or {}
        self._filter_fn      = None
        self.filter_error    = None

        self._auto_detected: set = set()

        # ── Trial bookkeeping ─────────────────────────────────────────────────
        self.unique = sorted(set(self.codes))
        self.by     = {c: np.where(self.codes == c)[0] for c in self.unique}
        self.cur    = self.unique[0]
        self.idx    = int(self.by[self.cur][0])
        self.t      = np.arange(len(sig)) / fs

        # Per-trial state dicts. MUST be initialised before any method that
        # references them (including _apply_filter_settings and _restore_session)
        self.onsets:        dict = {}
        self.offsets:       dict = {}
        self.metrics:       dict = {}
        self.joint_angles:  dict = {i: DEFAULT_JOINT_ANGLE for i in range(len(times))}
        self.invalid_trials: set = set()
        # Audit: trials shown on screen, and whether this session has known
        # that (and which marks were auto-placed) from the start. A session
        # saved before 1.2.0 did not record either.
        self.viewed:        set = set()
        self.audit_known         = True
        self.mvc_onsets:    dict = {}
        self.mvc_offsets:   dict = {}

        # Transient MVC click state
        self.mvc_mode        = False
        self.view_mvc        = False

        # ── Apply filter (needs self.metrics et al to be initialised first) ───
        if filter_settings:
            self._apply_filter_settings(filter_settings, redraw=False)

        # ── Restore from session if provided ─────────────────────────────────
        if session_data:
            self._restore_session(session_data)

        # ── Provisional marks ─────────────────────────────────────────────────
        self._autoplaced = set()       # trials already offered provisional marks
        # (trial_idx, dict_name) not yet confirmed; a restored session's own.
        self.provisional = set(getattr(self, "_restored_provisional", ()))
        self.auto_place_enabled = AUTO_PLACE_DEFAULT
        self._active_mark = None       # dict name of the marker keys move

        # ── Joint position per stimulus, from a position channel ─────────────
        # A session that recorded its choice (even "none") keeps it; an
        # older one, or a new file, looks for a position channel by name.
        if session_data and 'angle_channel' in session_data:
            self._init_angles(session_data.get('angle_channel') or '')
        else:
            self._init_angles()

    # ── Session ───────────────────────────────────────────────────────────────

    def to_session_dict(self) -> dict:
        """
        Serialise all user decisions to a JSON-safe dict.

        Keys for per-trial data are the stimulus timestamp (as a string
        with full float precision) rather than array indices.  This makes
        the session portable across re-opens where a different subset of
        stim codes may be chosen — the timestamps are stable, indices are not.
        """

        def _f(v):
            if isinstance(v, (np.floating, float)):
                return None if np.isnan(v) else float(v)
            if isinstance(v, (np.integer, int)):
                return int(v)
            return v

        def _by_ts(d: dict) -> dict:
            """Convert {array_idx: value} → {"stim_time_str": value}."""
            out = {}
            for idx, val in d.items():
                if 0 <= int(idx) < len(self.times):
                    ts_key = f"{self.times[int(idx)]:.6f}"
                    out[ts_key] = _f(val)
            return out

        def _invalid_by_ts() -> list:
            return [f"{self.times[i]:.6f}"
                    for i in self.invalid_trials
                    if 0 <= i < len(self.times)]

        def _angles_by_ts() -> dict:
            out = {}
            for idx, val in self.joint_angles.items():
                if 0 <= int(idx) < len(self.times):
                    ts_key = f"{self.times[int(idx)]:.6f}"
                    out[ts_key] = val
            return out

        # Stim-time of the currently viewed trial for position restore
        cur_stim_t = (f"{self.times[self.idx]:.6f}"
                      if 0 <= self.idx < len(self.times) else None)

        return {
            "schema":          2,          # v2 uses timestamp keys
            "onsets":          _by_ts(self.onsets),
            "offsets":         _by_ts(self.offsets),
            "mvc_onsets":      _by_ts(self.mvc_onsets),
            "mvc_offsets":     _by_ts(self.mvc_offsets),
            "joint_angles":    _angles_by_ts(),
            # The position channel used to sort angles ("" = none chosen).
            "angle_channel":   getattr(self, 'angle_channel', None) or '',
            "invalid_trials":  _invalid_by_ts(),
            # Audit (1.2.0+): auto-placed marks never confirmed, and trials
            # that were shown on screen.
            "provisional":     sorted([f"{self.times[i]:.6f}", n]
                                      for i, n in getattr(self, 'provisional', ())
                                      if 0 <= i < len(self.times)),
            "viewed":          sorted(f"{self.times[i]:.6f}" for i in self.viewed
                                      if 0 <= i < len(self.times)),
            "audit_known":     bool(self.audit_known),
            "filter_settings": self.filter_settings,
            "stim_var":        self.stim_var.get() if hasattr(self, 'stim_var') else self.cur,
            "cur_stim_t":      cur_stim_t,
            # Legacy fields kept for any v1 reader that might exist
            "cur_idx":         self.idx,
        }

    def _restore_session(self, data: dict):
        """
        Re-apply a previously saved session dict.

        Supports both schema v2 (timestamp keys, preferred) and the legacy
        v1 format (integer array-index keys).  v2 restores correctly even
        when a different stim-code subset is selected on re-open.
        """
        schema = int(data.get("schema", 1))

        if schema >= 2:
            # ── v2: keys are stim-time strings ──────────────────────────────
            # Build a lookup: rounded-timestamp-string → current array index
            ts_to_idx = {f"{t:.6f}": i for i, t in enumerate(self.times)}

            def _remap(d: dict) -> dict:
                """Map saved {ts: value} back to {current_idx: value}."""
                out = {}
                for ts_key, val in d.items():
                    if val is None:
                        continue
                    idx = ts_to_idx.get(ts_key)
                    if idx is not None:
                        out[idx] = val
                return out

            self.onsets       = _remap(data.get("onsets",     {}))
            self.offsets      = _remap(data.get("offsets",    {}))
            self.mvc_onsets   = _remap(data.get("mvc_onsets", {}))
            self.mvc_offsets  = _remap(data.get("mvc_offsets",{}))

            angles_raw = data.get("joint_angles", {})
            self.joint_angles = {}
            for ts_key, val in angles_raw.items():
                idx = ts_to_idx.get(ts_key)
                if idx is not None:
                    self.joint_angles[idx] = val
            # Fill any missing angles with the default
            for i in range(len(self.times)):
                self.joint_angles.setdefault(i, DEFAULT_JOINT_ANGLE)

            self.invalid_trials = set()
            for ts_key in data.get("invalid_trials", []):
                idx = ts_to_idx.get(ts_key)
                if idx is not None:
                    self.invalid_trials.add(idx)

            # Restore cursor position by stim time
            cur_ts = data.get("cur_stim_t")
            if cur_ts and cur_ts in ts_to_idx:
                saved_idx = ts_to_idx[cur_ts]
                if 0 <= saved_idx < len(self.times):
                    self.idx = saved_idx
                    code = self.codes[self.idx]
                    if code in self.by:
                        self.cur = code

            # Audit fields (1.2.0+). Without them, which marks were checked
            # and which trials were looked at is unknown, and the export
            # says "not recorded" rather than implying they all were.
            self.audit_known = bool(data.get("audit_known", False))
            self.viewed = {ts_to_idx[t] for t in data.get("viewed", []) if t in ts_to_idx}
            self._restored_provisional = {
                (ts_to_idx[t], n) for t, n in data.get("provisional", [])
                if t in ts_to_idx}

        else:
            self.audit_known = False
            # ── v1 legacy: keys are integer array indices ────────────────────
            # These are only reliable if exactly the same stim-code subset is
            # chosen — best-effort restore.
            self.onsets       = {int(k): v for k, v in data.get("onsets",     {}).items() if v is not None}
            self.offsets      = {int(k): v for k, v in data.get("offsets",    {}).items() if v is not None}
            self.mvc_onsets   = {int(k): v for k, v in data.get("mvc_onsets", {}).items() if v is not None}
            self.mvc_offsets  = {int(k): v for k, v in data.get("mvc_offsets",{}).items() if v is not None}
            self.joint_angles = {int(k): v for k, v in data.get("joint_angles",{}).items()}
            for i in range(len(self.times)):
                self.joint_angles.setdefault(i, DEFAULT_JOINT_ANGLE)
            self.invalid_trials = set(int(i) for i in data.get("invalid_trials", []))

            saved_idx = data.get("cur_idx", 0)
            if 0 <= saved_idx < len(self.times):
                self.idx = saved_idx
                code = self.codes[self.idx]
                if code in self.by:
                    self.cur = code

        # ── Common: restore filter then recompute metrics ────────────────────
        saved_filter = data.get("filter_settings")
        if saved_filter:
            self._apply_filter_settings(saved_filter, redraw=False)

        for i in range(len(self.times)):
            on  = self.onsets.get(i)
            off = self.offsets.get(i)
            if on is not None and off is not None:
                self.metrics[i] = calc_metrics(
                    self.sig, self.fs, on, off, self.times[i],
                    is_superimposed=(i in self.mvc_onsets),
                    chan_t0=self.chan_t0)

        # Mark all trials that already have MVC onsets as auto-detected
        # so navigation doesn't re-trigger the auto-view-switch
        for i in self.mvc_onsets:
            self._auto_detected.add(i)
        # Also mark resting twitch trials that already have onset/offset set
        for i in self.onsets:
            self._auto_detected.add(i)

    # ── Channels and quality ───────────────────────────────────────────────────

    def _channel_rate(self, name) -> float:
        """Sampling rate of channel *name* (the torque rate if unrecorded)."""
        return float(getattr(self.channel_data, 'fs', {}).get(name, self.fs))

    def _channel_start(self, name) -> float:
        return float(getattr(self.channel_data, 't_start', {}).get(name, 0.0))

    @property
    def chan_t0(self) -> float:
        """Start time (s) of the torque channel on the stimulus-time clock."""
        return float(getattr(self.channel_data, 't_start', {})
                     .get(self.torque_channel, 0.0))

    def _plateau_ratio(self, i):
        """(ratio, warning) for trial *i*, from the exporter's own rule."""
        from . import exporter_va_v2 as _E
        return _E._plateau_ratio(self.sig, self.fs, self.mvc_onsets,
                                 self.times, i, self.chan_t0)

    def _overall_quality(self, i) -> str:
        """Overall_Quality for trial *i*, exactly as the export will write it.

        Computed by the exporter from the current marks, so the label and
        the CSV cannot disagree (the submaximal check compares PreMVCPeak
        across MVC trials at the same joint angle, which needs every row).
        """
        from . import exporter_va_v2 as _E
        df = _E.build_results_dataframe(self)
        return str(df.loc[i, 'Overall_Quality'])

    # ── Trial actions ─────────────────────────────────────────────────────────

    def arrive(self):
        """Called whenever the current trial is shown: places its provisional
        marks (once), records that it was viewed, and on the first visit to a
        stimulus that landed on a contraction opens the MVC view."""
        self._maybe_autoplace(self.idx)
        self.viewed.add(self.idx)
        # If this trial has no MVC marks yet and it sits on a contraction,
        # show the wide MVC window so MVC marks can be placed, rather than the
        # confusing zoomed-in superimposed twitch view. Only once per trial.
        if (self.idx not in self.mvc_onsets
                and not self.mvc_mode
                and self.idx not in self._auto_detected):
            if self.on_contraction(self.idx):
                self.view_mvc = True
                self._auto_detected.add(self.idx)

    def go_to(self, i):
        """Make trial *i* current (and its code the current code)."""
        self.idx = int(i)
        self.cur = self.codes[self.idx]

    def step(self, delta):
        """Move *delta* trials within the current stim code, wrapping."""
        lst = self.by[self.cur]
        pos = lst.tolist().index(self.idx)
        self.idx = int(lst[(pos + delta) % len(lst)])

    def select_code(self, code):
        """Show the first trial of stim code *code*."""
        self.cur = code
        self.idx = int(self.by[self.cur][0])

    def toggle_invalid(self, i=None):
        i = self.idx if i is None else i
        if i in self.invalid_trials:
            self.invalid_trials.discard(i)
        else:
            self.invalid_trials.add(i)

    def clear_marks(self, i=None):
        """Clear all onset/offset/MVC marks for trial *i* (default current)."""
        i = self.idx if i is None else i
        self.onsets.pop(i, None)
        self.offsets.pop(i, None)
        self.mvc_onsets.pop(i, None)
        self.mvc_offsets.pop(i, None)
        self.metrics.pop(i, None)
        # Allow auto-view to trigger again for MVC trials
        self._auto_detected.discard(i)
        self.view_mvc = False

    def auto_detect_all(self):
        """Auto-detect onset/offset for all trials that have neither set yet.
        Returns (detected, failed)."""
        n_done = n_fail = 0
        for i in range(len(self.times)):
            if i in self.invalid_trials:
                continue
            if i in self.onsets and i in self.offsets:
                continue
            if self._auto_detect_twitch(i):
                n_done += 1
            else:
                n_fail += 1
        return n_done, n_fail

    # ── Filter and channel ────────────────────────────────────────────────────

    def apply_filter(self, settings: dict):
        """Build a filter from *settings* and re-apply it to sig_raw. Raises
        FilterSettingsError, keeping the filter in force, if it cannot be
        built: never falls back silently to a different one. Marks stay
        valid (they are times in seconds, not sample indices)."""
        from .filters import build_filter_fn
        settings = dict(settings or {})
        fn = build_filter_fn(settings, self.fs)
        self._filter_fn      = fn
        self.filter_settings = settings
        self.filter_error    = None

        if self._filter_fn is not None:
            self.sig = self._filter_fn(self.sig_raw.copy())
        else:
            self.sig = self.sig_raw.copy()

        # The torque channel's entry shows what is analysed (extra panel).
        self.channel_data[self.torque_channel] = self.sig

        # Recompute any already-marked metrics on the new signal
        for i in list(self.metrics.keys()):
            on  = self.onsets.get(i)
            off = self.offsets.get(i)
            if on is not None and off is not None:
                self.metrics[i] = calc_metrics(
                    self.sig, self.fs, on, off, self.times[i],
                    is_superimposed=(i in self.mvc_onsets),
                    chan_t0=self.chan_t0)

    def _apply_filter_settings(self, settings: dict, redraw: bool = True):
        """apply_filter, recording instead of raising a failure
        (filter_error), as at start-up and on restoring a session."""
        from .filters import FilterSettingsError
        try:
            self.apply_filter(settings)
        except FilterSettingsError as exc:
            self.filter_error = str(exc)

    def switch_torque_channel(self, new_ch, decide_flip=None) -> bool:
        """Analyse channel *new_ch* instead. Everything the analysis uses is
        rebuilt for it: its own sampling rate, its own polarity decision and
        the filter at that rate. Marks made on the old signal are cleared.

        *decide_flip(raw, fs)* returns (signal, flipped); by default the
        polarity rule decides on its own (flip_polarity_v2.suggest_flip).
        Raises FilterSettingsError, changing nothing, when the filter in force
        cannot be built at the new channel's rate. Returns False when
        *new_ch* is the current channel or not in the recording."""
        if new_ch == self.torque_channel or new_ch not in self.channel_data:
            return False
        from .filters import build_filter_fn
        fs_new = self._channel_rate(new_ch)
        fn = build_filter_fn(self.filter_settings, fs_new)
        raw = np.asarray(self._raw_channels[new_ch], dtype=float).copy()
        if decide_flip is None:
            from .flip_polarity_v2 import suggest_flip
            flip, _ = suggest_flip(raw, fs_new)
            raw, flipped = (-raw if flip else raw), bool(flip)
        else:
            raw, flipped = decide_flip(raw, fs_new)

        old_ch = self.torque_channel
        if old_ch in self._raw_channels:
            self.channel_data[old_ch] = self._raw_channels[old_ch]
        self.torque_channel = new_ch
        self.fs = fs_new
        self.flipped = bool(flipped)
        self.sig_raw = raw
        self._filter_fn = fn
        self.sig = fn(raw.copy()) if fn is not None else raw.copy()
        self.channel_data[new_ch] = self.sig
        self.t = np.arange(len(self.sig)) / self.fs

        # Marks were made on the old signal.
        self.onsets.clear()
        self.offsets.clear()
        self.mvc_onsets.clear()
        self.mvc_offsets.clear()
        self.metrics.clear()
        self._auto_detected.clear()
        self._autoplaced.clear()
        self.provisional.clear()
        self.mvc_mode = False
        return True
