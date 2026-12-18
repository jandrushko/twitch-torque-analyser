"""
twitch_torque.inspector
~~~~~~~~~~~~~~~~~~~~~~~
TwitchInspectorWindow — interactive per-trial review window.

Left-click  = onset  (green dashed line)
Right-click = offset (red   dashed line)
Mouse wheel = zoom in time (Shift: torque); Shift+Left/Right nudges the
active marker one sample (Ctrl+Shift: ten), Tab swaps it.

Preserves zoom between clicks.  All user decisions (onset, offset, MVC
marks, joint angles, invalid flags) are held in instance dicts and can
be serialised to/from JSON for session persistence.
"""

from __future__ import annotations
import numpy as np
import tkinter as tk
from tkinter import ttk, messagebox
from collections import OrderedDict

from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk

from .metrics import calc_metrics
from .filters import describe as describe_filter
from .inspector_interaction import InspectorInteractionMixin
from .overlays import OverlayMixin
from .inspector_angles import AnglesMixin

# ── display constants ─────────────────────────────────────────────────────────
# The twitch and MVC windows are shared with the PNG figures, so a figure
# shows what the analyst saw.
from .figures import TWITCH_PRE_S, TWITCH_POST_S, MVC_PAD_S, FIG_RIGHT_MARGIN

#: Seconds either side of the stimulus in the overview strip. Wide enough to
#: show the whole contraction and the rest either side of it.
OVERVIEW_PAD_S = 10.0
_ON_CONTRACTION_COLOUR = '#b26b00'      # dark amber: readable as text on white
_SPAN_COLOUR = '#fbb315'
DEFAULT_JOINT_ANGLE  = '80deg'
DEFAULT_JOINT_ANGLES = ['80deg', '30deg']


class TwitchInspectorWindow(InspectorInteractionMixin, AnglesMixin, OverlayMixin):
    """
    Full-screen interactive inspector for one loaded Spike2 file.

    Parameters
    ----------
    parent        : tk.Tk or tk.Toplevel root
    sig           : np.ndarray — torque signal
    fs            : float      — sampling rate (Hz)
    times         : array-like — stimulus times (s)
    codes         : array-like — stim codes (one per time)
    input_file    : str        — source file path (for title / save naming)
    channel_data  : dict       — all parsed waveform channels
    torque_channel: str        — name of the torque channel
    on_finish     : callable(inspector) | None
                    Called when the user clicks "Save & Finish".
                    Receives this inspector instance so the caller can
                    save outputs and update dataset session status.
    session_data  : dict | None — previously saved session to restore
    """

    def __init__(self, parent, sig, fs, times, codes, input_file="",
                 channel_data=None, torque_channel="",
                 on_finish=None, session_data=None,
                 sig_raw=None, filter_settings=None):

        self.parent        = parent
        self.sig           = sig
        self.fs            = fs
        self.times         = np.array(times)
        self.codes         = np.array(codes)
        self.input_file    = input_file
        # The inspector's OWN copy. It replaces the torque channel's entry
        # with the flipped, filtered signal (so the extra-channel panel shows
        # what is being analysed); writing that into the app's dict would
        # make the app's "raw" data flipped and filtered too, and a second
        # inspector open would flip and filter it again.
        self.channel_data  = (channel_data.copy() if channel_data else {})
        # Untouched recorded signals, for switching the torque channel.
        self._raw_channels = (channel_data.copy() if channel_data else {})
        self.torque_channel = torque_channel
        # Polarity decision for the torque channel; the app sets it after
        # construction, and a channel switch makes a new one.
        self.flipped = False
        self.on_finish     = on_finish

        # Raw (pre-filter) signal — kept so filter can be re-applied live
        self.sig_raw         = sig_raw if sig_raw is not None else sig.copy()
        self.filter_settings: dict = filter_settings or {}
        self._filter_fn      = None

        self._auto_detected: set = set()

        # ── Trial bookkeeping ─────────────────────────────────────────────────
        self.unique = sorted(set(self.codes))
        self.by     = {c: np.where(self.codes == c)[0] for c in self.unique}
        self.cur    = self.unique[0]
        self.idx    = int(self.by[self.cur][0])
        self.t      = np.arange(len(sig)) / fs

        # Per-trial state dicts — MUST be initialised before any method that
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
        self.saved_xlim      = None
        self.saved_ylim      = None

        # ── Apply filter (needs self.metrics et al to be initialised first) ───
        if filter_settings:
            self._apply_filter_settings(filter_settings, redraw=False)

        # ── Restore from session if provided ─────────────────────────────────
        if session_data:
            self._restore_session(session_data)

        # ── Joint position per stimulus, from a position channel ─────────────
        # A session that recorded its choice (even "none") keeps it; an
        # older one, or a new file, looks for a position channel by name.
        if session_data and 'angle_channel' in session_data:
            self._init_angles(session_data.get('angle_channel') or '')
        else:
            self._init_angles()

        # ── Build window ─────────────────────────────────────────────────────
        self.window = tk.Toplevel(parent)
        self.window.title(f"Twitch Torque Inspector — {input_file}")
        if getattr(self, 'filter_error', None):
            # Raised before the window existed (start-up or session restore).
            self.window.after(300, lambda: messagebox.showerror(
                'Filter not applied',
                f'The saved filter settings cannot be used: {self.filter_error}\n'
                f'The filter in force is kept ({describe_filter(self.filter_settings)}). '
                'Choose a filter in the Filter controls to change it.',
                parent=self.window))

        # Maximise — must call update_idletasks first so the window is
        # actually mapped before we try to change its state, otherwise
        # the zoomed/attribute call silently does nothing on some platforms.
        self.window.update_idletasks()
        try:
            import sys as _sys
            if _sys.platform == "win32":
                self.window.state("zoomed")
            elif _sys.platform == "darwin":
                # macOS: state("zoomed") works but may need the window visible
                self.window.state("zoomed")
            else:
                # Linux/X11: try both common approaches
                try:
                    self.window.attributes("-zoomed", True)
                except Exception:
                    w = self.window.winfo_screenwidth()
                    h = self.window.winfo_screenheight()
                    self.window.geometry(f"{w}x{h}+0+0")
        except Exception:
            self.window.geometry("1400x900")

        self.window.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_gui()
        self._draw()
        self.canvas.draw()
        if self.angles_need_review():
            self.window.after(400, lambda: self.open_angle_dialog(
                DEFAULT_JOINT_ANGLE, DEFAULT_JOINT_ANGLES))

    # ── GUI construction ─────────────────────────────────────────────────────

    def _build_gui(self):
        """Build all GUI widgets inside self.window."""

        # ── Figure: torque (top) + EMG (bottom, optional) ────────────────────
        # A plain Figure embedded in this window. pyplot would also create a
        # hidden Tk interpreter per inspector and keep the figure registered
        # after the window closed.
        # Three panels: an overview of the whole contraction (top), the
        # working view where marks are placed (middle), and an optional extra
        # channel (bottom). Only the middle one takes clicks.
        self.fig = Figure(figsize=(10, 8.2))
        self.ax_ov, self.ax, self.ax_emg = self.fig.subplots(
            3, 1,
            gridspec_kw={'height_ratios': [1.25, 3, 1.5]},
            sharex=False,   # each panel has its own x-range
        )
        self._ov_span = None
        self._extra_shown = None
        self.fig.subplots_adjust(right=FIG_RIGHT_MARGIN, hspace=0.40)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.window)
        self.canvas.get_tk_widget().pack(fill='both', expand=True)
        self.toolbar = NavigationToolbar2Tk(self.canvas, self.window)
        self.toolbar.update()
        # Connects _on_press BEFORE _click, so a press that grabs a marker
        # can stop _click from also placing one. Do not add a separate
        # mpl_connect for _click here.
        self._install_interaction()

        # ── Bottom control rows ───────────────────────────────────────────────
        # Row 1: navigation + stim code selector + finish
        bar1 = tk.Frame(self.window)
        bar1.pack(side='bottom', fill='x', pady=4)

        tk.Label(bar1, text='Stim code:').pack(side='left', padx=(8, 4))
        self.stim_var = tk.StringVar(value=self.cur)
        tk.OptionMenu(bar1, self.stim_var, *self.unique,
                      command=self._change).pack(side='left')

        tk.Button(bar1, text='◀  Back', width=8,
                  command=self._back).pack(side='left', padx=(10, 2))
        tk.Button(bar1, text='Next  ▶', width=8,
                  command=self._next).pack(side='left', padx=2)
        tk.Label(bar1, text='(← →)', fg='#888',
                 font=('TkDefaultFont', 8)).pack(side='left', padx=(2, 0))

        self.auto_place_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            bar1, text='Auto-place markers', variable=self.auto_place_var,
            command=lambda: setattr(self, 'auto_place_enabled',
                                    self.auto_place_var.get())
        ).pack(side='left', padx=(12, 0))

        self.trial_lbl = tk.Label(bar1, text='', width=20, anchor='w',
                                  font=('TkDefaultFont', 9))
        self.trial_lbl.pack(side='left', padx=8)

        tk.Button(bar1, text='Toggle MVC View',
                  command=self._toggle_view).pack(side='left', padx=6)

        tk.Button(bar1, text='⚡ Auto-detect',
                  command=self._on_auto_detect_current,
                  ).pack(side='left', padx=(6, 2))
        tk.Button(bar1, text='⚡ All',
                  command=self._on_auto_detect_all,
                  ).pack(side='left', padx=(0, 6))

        tk.Button(bar1, text='🔧  Filter…',
                  command=self._configure_filter_live).pack(side='left', padx=6)

        self._filter_status_lbl = tk.Label(
            bar1, text='No filter', fg='#888',
            font=('TkDefaultFont', 8), anchor='w')
        self._filter_status_lbl.pack(side='left', padx=(0, 10))

        tk.Button(bar1, text='💾  Save & Finish',
                  bg='#4caf50', fg='white',
                  font=('TkDefaultFont', 10, 'bold'),
                  command=self._finish).pack(side='right', padx=12)

        # Row 2: torque channel switcher + joint angle + trial validity
        bar2 = tk.Frame(self.window)
        bar2.pack(side='bottom', fill='x', pady=2)

        # Torque channel selector — lets user switch mid-session if wrong channel loaded
        all_ch = list(self.channel_data.keys())
        tk.Label(bar2, text='Torque channel:').pack(side='left', padx=(8, 4))
        self.torque_ch_var = tk.StringVar(value=self.torque_channel or (all_ch[0] if all_ch else ''))
        self.torque_ch_box = ttk.Combobox(bar2, textvariable=self.torque_ch_var,
                                           width=16, values=all_ch, state='readonly')
        self.torque_ch_box.pack(side='left')
        tk.Button(bar2, text='Switch', command=self._switch_torque_channel).pack(
            side='left', padx=(4, 16))

        tk.Label(bar2, text='Joint angle:').pack(side='left', padx=(0, 4))
        self.angle_var = tk.StringVar(value=DEFAULT_JOINT_ANGLE)
        self.angle_box = ttk.Combobox(bar2, textvariable=self.angle_var,
                                      width=8, values=DEFAULT_JOINT_ANGLES)
        self.angle_box.pack(side='left')
        tk.Button(bar2, text='Set', command=self._set_angle).pack(
            side='left', padx=(4, 12))
        self._build_angle_controls(bar2, DEFAULT_JOINT_ANGLE, DEFAULT_JOINT_ANGLES)

        self.invalid_btn = tk.Button(bar2, text='Mark Invalid',
                                     command=self._toggle_invalid, width=14)
        self.invalid_btn.pack(side='left')
        # The platform's own button colours, to restore after "Clear Invalid"
        # ('SystemButtonFace' exists only on Windows; Linux and macOS Tk
        # reject it).
        self._btn_colours = (self.invalid_btn.cget('bg'), self.invalid_btn.cget('fg'))

        tk.Button(bar2, text='🗑 Clear marks',
                  command=self._clear_current_marks,
                  width=13).pack(side='left', padx=(6, 0))

        # Extra channel selector — includes ALL channels (even the primary torque
        # channel) so users can see a wider time context of the torque signal
        extra_options = ['None'] + list(self.channel_data.keys())
        tk.Label(bar2, text='Extra channel:').pack(side='left', padx=(16, 4))
        self.emg_var = tk.StringVar(value='None')
        self.emg_box = ttk.Combobox(bar2, textvariable=self.emg_var,
                                    width=14, values=extra_options,
                                    state='readonly')
        self.emg_box.pack(side='left')
        # Extra channel context width slider
        tk.Label(bar2, text='  Context:').pack(side='left')
        self._extra_ctx_var = tk.DoubleVar(value=3.0)   # seconds either side of stim
        ctx_spin = ttk.Spinbox(bar2, from_=0.5, to=30.0, increment=0.5,
                               textvariable=self._extra_ctx_var, width=5)
        ctx_spin.pack(side='left')
        tk.Label(bar2, text='s').pack(side='left', padx=(2, 0))
        self.emg_var.trace_add('write', lambda *_: self._draw(preserve=True))
        self._extra_ctx_var.trace_add('write', lambda *_: self._draw(preserve=True))

        # Row 3: quality status label
        bar3 = tk.Frame(self.window)
        bar3.pack(side='bottom', fill='x')
        tk.Label(bar3, text='Quality:').pack(side='left', padx=(8, 4))
        self.quality_label = tk.Label(bar3, text='—',
                                      font=('TkDefaultFont', 10, 'bold'),
                                      width=40, anchor='w')
        self.quality_label.pack(side='left')

        # Instruction hint. A Tk label: text on the axes is wiped by the
        # first redraw.
        tk.Label(bar3, fg='dimgray', text=(
            'Left-click = Onset  |  Right-click = Offset  |  Drag a marker to move it  |  '
            'Wheel = zoom (Shift: torque)  |  Shift+←/→ = nudge active marker '
            '(Ctrl: ×10)  |  Tab = other marker  |  ←/→ = trial'),
        ).pack(side='right', padx=8)

    # ── Session serialisation ────────────────────────────────────────────────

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

    # ── State helpers ────────────────────────────────────────────────────────

    def _save_current_angle(self):
        val = self.angle_var.get().strip()
        if val:
            self.joint_angles[self.idx] = val
            existing = list(self.angle_box['values'])
            if val not in existing:
                self.angle_box['values'] = sorted(set(existing + [val]))

    def _set_angle(self):
        self._save_current_angle()
        self._draw(preserve=True)

    def _toggle_invalid(self):
        if self.idx in self.invalid_trials:
            self.invalid_trials.discard(self.idx)
        else:
            self.invalid_trials.add(self.idx)
        self._draw(preserve=True)

    def _clear_current_marks(self):
        """Clear all onset/offset/MVC marks for the current trial."""
        self.onsets.pop(self.idx, None)
        self.offsets.pop(self.idx, None)
        self.mvc_onsets.pop(self.idx, None)
        self.mvc_offsets.pop(self.idx, None)
        self.metrics.pop(self.idx, None)
        # Allow auto-view to trigger again for MVC trials
        self._auto_detected.discard(self.idx)
        self.view_mvc = False
        self._draw(preserve=False)

    def _update_invalid_btn(self):
        if self.idx in self.invalid_trials:
            self.invalid_btn.config(text='Clear Invalid',
                                    bg='#f44336', fg='white')
        else:
            bg, fg = self._btn_colours
            self.invalid_btn.config(text='Mark Invalid', bg=bg, fg=fg)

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

    def _update_quality_label(self, i):
        q = self._overall_quality(i)
        if q == 'INVALID':
            colour, text = '#9e9e9e', '⊘  INVALID (manually excluded)'
        elif q == 'FLAG':
            colour, text = '#f44336', '⚠  FLAG – check plateau / MVC effort'
        else:
            colour, text = '#4caf50', '✓  OK'
        self.quality_label.config(text=text, fg=colour)

    # ── Navigation ───────────────────────────────────────────────────────────

    def _change(self, *_):
        self._save_current_angle()
        self.cur = self.stim_var.get()
        self.idx = int(self.by[self.cur][0])
        self.saved_xlim = self.saved_ylim = None
        self._draw()

    def _next(self):
        self._save_current_angle()
        lst = self.by[self.cur]
        pos = lst.tolist().index(self.idx)
        self.idx = int(lst[(pos + 1) % len(lst)])
        self.saved_xlim = self.saved_ylim = None
        self._draw()

    def _back(self):
        self._save_current_angle()
        lst = self.by[self.cur]
        pos = lst.tolist().index(self.idx)
        self.idx = int(lst[(pos - 1) % len(lst)])
        self.saved_xlim = self.saved_ylim = None
        self._draw()

    def _toggle_view(self):
        self.view_mvc = not self.view_mvc
        self._draw(preserve=False)

    def _on_auto_detect_current(self):
        """Auto-detect onset/offset for the current trial and redraw."""
        # Check if this looks like a superimposed twitch first
        is_superimposed = self.on_contraction(self.idx)
        above = self.levels.above_rest(self.stim_index(self.idx))

        found = self._auto_detect_twitch(self.idx)
        if not found:
            from tkinter import messagebox as _mb
            if is_superimposed:
                _mb.showinfo('Auto-detect — superimposed twitch',
                             'The torque before this stimulus is ~{:.0f} above rest, so it '
                             'looks like a superimposed twitch during an MVC.\n\n'
                             'Auto-detect cannot work on MVC plateau signals.\n\n'
                             'Use  Toggle MVC View  to zoom out and place MVC onset/offset '
                             'marks manually (left-click = onset, right-click = offset).'.format(above),
                             parent=self.window)
            else:
                _mb.showinfo('Auto-detect',
                             'Could not find a clear twitch in this window.\n'
                             'Please set onset/offset manually.',
                             parent=self.window)
        self._draw(preserve=False)

    def _on_auto_detect_all(self):
        """Auto-detect for all trials without existing marks."""
        n_done, n_fail = self._auto_detect_all()
        from tkinter import messagebox as _mb
        _mb.showinfo('Auto-detect all',
                     f'Detected: {n_done} trial(s)\n'
                     f'Failed / skipped: {n_fail} trial(s)\n\n'
                     'Trials that already had onset/offset marks were not changed.\n'
                     'Review each trial and adjust marks as needed.',
                     parent=self.window)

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

    def _auto_detect_all(self):
        """Auto-detect onset/offset for all trials that have neither set yet."""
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
        self._draw(preserve=False)
        return n_done, n_fail

    # ── Click handler ────────────────────────────────────────────────────────

    def _click(self, ev):
        if ev.inaxes is not self.ax:
            return

        # A press that grabbed an existing marker is a drag, not a new mark.
        if getattr(self, "_drag", None) is not None:
            return

        # While the toolbar's zoom or pan tool is on, a press belongs to it:
        # starting a zoom box must not also drop a marker where it began.
        if getattr(getattr(self, "toolbar", None), "mode", ""):
            return

        if self.view_mvc:
            if ev.button == 1:
                self.mvc_onsets[self.idx]  = ev.xdata
                self._confirm(self.idx, "mvc_onsets")
            elif ev.button == 3:
                self.mvc_offsets[self.idx] = ev.xdata
                self._confirm(self.idx, "mvc_offsets")
            # If both marks are now set, automatically switch to twitch view
            # so the user can immediately review and set the superimposed onset/offset
            if (self.idx in self.mvc_onsets and self.idx in self.mvc_offsets):
                self.view_mvc = False
            self._draw(preserve=False)
            return

        if ev.button == 1:
            self.onsets[self.idx]  = ev.xdata
            self._confirm(self.idx, "onsets")
        elif ev.button == 3:
            self.offsets[self.idx] = ev.xdata
            self._confirm(self.idx, "offsets")
        self._draw(preserve=True)

    # ── Live filter controls ─────────────────────────────────────────────────

    def _apply_filter_settings(self, settings: dict, redraw: bool = True):
        """
        Build a filter function from *settings* and re-apply it to sig_raw.
        Updates self.sig in-place so all existing marks remain valid
        (they store times in seconds, not sample indices).
        """
        from .filters import build_filter_fn, FilterSettingsError
        settings = dict(settings or {})
        try:
            fn = build_filter_fn(settings, self.fs)
        except FilterSettingsError as exc:
            # Keep whatever filter is in force; never fall back silently to
            # a different one.
            if hasattr(self, 'window'):
                messagebox.showerror('Filter not applied',
                                     f'These filter settings cannot be used: {exc}',
                                     parent=self.window)
            else:
                self.filter_error = str(exc)
            return

        self._filter_fn      = fn
        self.filter_settings = settings

        # Re-apply to raw signal
        if self._filter_fn is not None:
            self.sig = self._filter_fn(self.sig_raw.copy())
        else:
            self.sig = self.sig_raw.copy()

        # Update all channel_data copies that equal the old torque channel
        # (so the extra-channel panel is also updated if torque is selected)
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

        # Update filter status label
        if hasattr(self, '_filter_status_lbl'):
            from .filters import describe
            on = fn is not None
            self._filter_status_lbl.config(
                text=describe(settings) if on else 'No filter',
                fg='#2196F3' if on else '#888')

        if redraw:
            self._draw()

    def _configure_filter_live(self):
        """
        Open the filter preview popup from inside the inspector.
        On acceptance, re-filters the raw signal and redraws immediately.
        All existing onset/offset/MVC marks are preserved.
        """
        from .filter_preview import preview_and_choose_filter

        # Preview around the current trial. The whole raw signal is passed
        # with stimulus times on its own clock, as the app does; passing a
        # slice with absolute times made the preview look in the wrong place.
        cen = self.stim_on_signal_clock(self.idx)
        fn, settings = preview_and_choose_filter(
            self.window,
            self.sig_raw,
            self.fs,
            stim_times=np.array([cen]),
            initial=self.filter_settings,
        )

        if fn is None and settings is None:
            # Cancelled — check if user wants to clear the filter
            if self.filter_settings and messagebox.askyesno(
                    'Remove filter?',
                    'Clear the current filter and show the raw signal?',
                    parent=self.window):
                self._apply_filter_settings({})
        elif settings is not None:
            self._apply_filter_settings(settings)

    def _switch_torque_channel(self):
        """
        Switch the primary torque signal to a different channel without
        closing the inspector.  Clears all onset/offset/MVC marks since
        they were made on the old signal.
        """
        new_ch = self.torque_ch_var.get()
        if new_ch == self.torque_channel or new_ch not in self.channel_data:
            return
        if self.onsets or self.offsets or self.mvc_onsets:
            from tkinter import messagebox as _mb
            if not _mb.askyesno(
                    'Switch channel?',
                    f'Switch torque channel to "{new_ch}"?\n\n'
                    'All current onset/offset/MVC marks will be cleared.',
                    parent=self.window):
                # Revert combobox
                self.torque_ch_var.set(self.torque_channel)
                return
        # Everything the analysis uses is rebuilt for the new channel: its
        # own sampling rate, its own polarity decision and the filter at that
        # rate. Build the filter first, so an impossible one stops the switch
        # rather than leaving a half-switched inspector.
        from .filters import build_filter_fn, FilterSettingsError
        from .flip_polarity_v2 import auto_flip_if_needed
        fs_new = self._channel_rate(new_ch)
        try:
            fn = build_filter_fn(self.filter_settings, fs_new)
        except FilterSettingsError as exc:
            messagebox.showerror(
                'Channel not switched',
                f'The filter in force cannot be used on "{new_ch}" at '
                f'{fs_new:g} Hz: {exc}', parent=self.window)
            self.torque_ch_var.set(self.torque_channel)
            return
        raw, flipped = auto_flip_if_needed(
            np.asarray(self._raw_channels[new_ch], dtype=float).copy(),
            fs_new, parent=self.window)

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
        if self.emg_var.get() == new_ch:
            self.emg_var.set('None')
        self.saved_xlim = self.saved_ylim = None
        self._draw()

    def _draw_emg_panel(self, win_left, win_right):
        """
        Render the extra channel panel.

        The extra channel shows a WIDER context window (user-configurable,
        default ±3 s around the stim) so slow signals are fully visible.
        A shaded rectangle marks the region currently shown in the top panel.
        Onset/offset and stim lines are mirrored from the torque panel.
        """
        self.ax_emg.cla()
        emg_ch = self.emg_var.get() if hasattr(self, 'emg_var') else 'None'
        shown = emg_ch != 'None' and emg_ch in self.channel_data
        self._layout_panels(shown)
        if not shown:
            return

        arr = self.channel_data[emg_ch]
        # The extra channel at its OWN rate and start, placed on the torque
        # trace's clock. Channels in one .smr can differ in both.
        fs_x = self._channel_rate(emg_ch)
        t0_x = self._channel_start(emg_ch) - self.chan_t0

        # Extra channel uses its own wider context window
        ctx_s   = float(self._extra_ctx_var.get()) if hasattr(self, '_extra_ctx_var') else 3.0
        cen     = self.stim_on_signal_clock(self.idx)
        ex_left  = max(t0_x, cen - ctx_s)
        ex_right = min(t0_x + len(arr) / fs_x, cen + ctx_s)
        e0 = max(0, int((ex_left - t0_x) * fs_x))
        e1 = min(len(arr), int(np.ceil((ex_right - t0_x) * fs_x)))

        self.ax_emg.plot(t0_x + np.arange(e0, e1) / fs_x, arr[e0:e1],
                         color='steelblue', lw=0.8, label=emg_ch)

        # Shaded region = what the top torque panel is currently showing
        self.ax_emg.axvspan(win_left, win_right,
                            color='gold', alpha=0.18, zorder=0,
                            label='Top panel view')

        # Mirror onset / offset / stim lines
        on  = self.onsets.get(self.idx)
        off = self.offsets.get(self.idx)
        self.ax_emg.axvline(self.stim_on_signal_clock(self.idx), color='grey', ls='--', lw=0.9)
        if on  is not None: self.ax_emg.axvline(on,  color='green', ls='-.', lw=1)
        if off is not None: self.ax_emg.axvline(off, color='red',   ls='-.', lw=1)

        self.ax_emg.set_xlim(ex_left, ex_right)
        self.ax_emg.set_ylabel(emg_ch, fontsize=7)
        self.ax_emg.tick_params(labelsize=7)
        self.ax_emg.set_xlabel('Time (s)')

        # Zoom buttons drawn as text annotations (no extra widgets needed)
        # Users can also use the matplotlib toolbar to zoom/pan

    # ── Overview strip ───────────────────────────────────────────────────────

    def _layout_panels(self, extra_shown):
        """Give the extra channel's space to the working view when there is
        no extra channel, instead of leaving it blank."""
        if extra_shown == self._extra_shown:
            return
        self._extra_shown = extra_shown
        gs = self.ax.get_subplotspec().get_gridspec()
        gs.set_height_ratios([1.25, 3, 1.5] if extra_shown else [1.25, 4.5, 0.001])
        for a in (self.ax_ov, self.ax, self.ax_emg):
            a.set_position(a.get_subplotspec().get_position(self.fig))
        self.ax_emg.set_visible(extra_shown)

    def _on_main_xlim(self, ax):
        span = getattr(self, '_ov_span', None)
        if span is None:
            return
        x0, x1 = ax.get_xlim()
        span.set_x(x0)
        span.set_width(x1 - x0)
        self.canvas.draw_idle()

    def _draw_overview(self, win_left, win_right):
        """The torque around this stimulus, zoomed out far enough to show
        the whole contraction, with the working view boxed. Answers at a
        glance whether the stimulus landed on a contraction, which the
        working view's y-axis alone can hide."""
        ax = self.ax_ov
        ax.cla()
        cen = self.stim_on_signal_clock(self.idx)
        lo_t = max(0.0, cen - OVERVIEW_PAD_S)
        hi_t = min(self.t[-1], cen + OVERVIEW_PAD_S)
        s0 = max(0, int(lo_t * self.fs))
        s1 = min(len(self.sig), int(hi_t * self.fs) + 1)
        step = max(1, (s1 - s0) // 4000)            # ~4000 points is plenty
        ax.plot(self.t[s0:s1:step], self.sig[s0:s1:step], lw=0.8, color='#257de0')

        i_s = self.stim_index(self.idx)
        rest = self.levels.local_rest(i_s)
        ax.axhline(rest, color='#8a8a8a', lw=0.8, ls=':')
        for j, t in enumerate(self.times):
            tj = t - self.chan_t0
            if lo_t <= tj <= hi_t and j != self.idx:
                ax.axvline(tj, color='#b0b0b0', lw=0.8, ls='--')
        ax.axvline(cen, color='#333333', lw=1.2, ls='--')
        for d, col in ((self.mvc_onsets, 'green'), (self.mvc_offsets, 'red')):
            if self.idx in d:
                ax.axvline(d[self.idx], color=col, lw=1.0, ls='--')

        self._ov_span = ax.axvspan(win_left, win_right, color=_SPAN_COLOUR,
                                   alpha=0.25, zorder=0)
        above = self.levels.above_rest(i_s)
        rng = self.levels.range(i_s)
        ax.set_xlim(lo_t, hi_t)
        # The same y-scale for every trial (rest to the recording's top), so
        # a contraction always looks tall and a resting twitch small.
        if rng > 0:
            seg = self.sig[s0:s1]
            ax.set_ylim(min(rest, float(seg.min())) - 0.05 * rng,
                        max(self.levels.top, float(seg.max())) + 0.05 * rng)
        ax.tick_params(labelsize=7)
        ax.set_ylabel('Torque', fontsize=7)

        pct = 100 * above / rng if rng > 0 else 0.0
        if self.on_contraction(self.idx):
            txt = f'▲ ON A CONTRACTION: {above:.0f} above rest before the stimulus ({pct:.0f}% of range)'
            col, weight = _ON_CONTRACTION_COLOUR, 'bold'
        else:
            txt = f'At rest before the stimulus ({above:+.1f}, {pct:.0f}% of range)'
            col, weight = '#555555', 'normal'
        ax.set_title(f'Overview ±{OVERVIEW_PAD_S:g} s   ·   {txt}',
                     fontsize=8, color=col, fontweight=weight, loc='left')

    def _contraction_badge(self, ax):
        """The same answer inside the working view, where the eye is."""
        if self.on_contraction(self.idx):
            ax.text(0.99, 0.97, '▲ on a contraction', transform=ax.transAxes,
                    ha='right', va='top', fontsize=9, fontweight='bold',
                    color=_ON_CONTRACTION_COLOUR,
                    bbox=dict(boxstyle='round,pad=0.25', fc='white',
                              ec=_ON_CONTRACTION_COLOUR, lw=1))

    # ── Main draw routine ────────────────────────────────────────────────────

    def _draw(self, preserve=False):
        """
        Single-pass draw routine.  One ax.cla() at the top, then exactly one
        branch plots the signal and returns.  No double-clears, no stale plots.
        """
        cen = self.stim_on_signal_clock(self.idx)

        # Provisional marks for this trial, placed once on first arrival.
        self._maybe_autoplace(self.idx)

        # ── Sync UI widgets ───────────────────────────────────────────────────
        self.angle_var.set(self.joint_angles.get(self.idx, DEFAULT_JOINT_ANGLE))
        self._update_invalid_btn()
        lst = self.by[self.cur]
        pos = lst.tolist().index(self.idx) + 1
        self.trial_lbl.config(
            text=f'Trial {pos}/{len(lst)}  (global {self.idx + 1})')

        # ── Save zoom before clearing ─────────────────────────────────────────
        if preserve:
            self.saved_xlim = self.ax.get_xlim()
            self.saved_ylim = self.ax.get_ylim()

        self.viewed.add(self.idx)

        # ── Single clear ──────────────────────────────────────────────────────
        self.ax.cla()
        # Keep the overview's box on whatever the working view shows,
        # including after toolbar zoom and pan. Reconnected here because
        # cla() discards an Axes' callbacks.
        self.ax.callbacks.connect('xlim_changed', self._on_main_xlim)

        angle_str   = f'  [{self.joint_angles.get(self.idx, "")}{self.position_text(self.idx)}]'
        invalid_str = '  [INVALID]' if self.idx in self.invalid_trials else ''

        # ── Auto-set MVC view on first visit to a high-baseline trial ──────────
        # If this trial has no MVC marks yet and the baseline is high (MVC plateau),
        # automatically switch to the wide MVC view so the user can place marks —
        # rather than showing the confusing zoomed-in superimposed twitch view.
        if (self.idx not in self.mvc_onsets
                and not self.mvc_mode
                and self.idx not in self._auto_detected):
            if self.on_contraction(self.idx):
                self.view_mvc = True   # show wide MVC window automatically
                self._auto_detected.add(self.idx)  # only auto-switch once

        # ══════════════════════════════════════════════════════════════════════
        # BRANCH C — MVC view (Toggle MVC View button active)
        # Shows the wide ±6s window whether or not MVC marks are set,
        # so the user can click to place onset/offset on the plateau.
        # ══════════════════════════════════════════════════════════════════════
        if self.view_mvc:
            win_left  = max(0.0, cen - MVC_PAD_S)
            win_right = min(self.t[-1], cen + MVC_PAD_S)
            s0 = max(0, int(win_left  * self.fs))
            s1 = min(len(self.sig), int(win_right * self.fs))
            self.ax.plot(self.t[s0:s1], self.sig[s0:s1], label='Torque')
            if self.idx in self.mvc_onsets:
                _, plateau_warn = self._plateau_ratio(self.idx)
                flag = 'FLAG' if plateau_warn else 'OK'
                self.render_mvc_overlays(self.ax, self.idx, va_pct=np.nan,
                                         flag=flag, plateau_warn=plateau_warn)
                title_suffix = ''
            else:
                # No marks yet — show stim line and instructions
                self.ax.axvline(cen, color='grey', ls='--', label='Stim')
                title_suffix = '  —  left-click = MVC onset,  right-click = MVC offset'
            seg = self.sig[s0:s1]
            _autoscale(self.ax, seg, win_left, win_right)
            self.ax.set(xlabel='Time (s)', ylabel='Torque (Nm)',
                        title=f'MVC View — Trial {self.idx + 1}{angle_str}{invalid_str}{title_suffix}')
            _leg(self.ax)
            if self._keep_zoom(preserve):
                self.ax.set_xlim(self.saved_xlim)
                self.ax.set_ylim(self.saved_ylim)
            self._contraction_badge(self.ax)
            self._highlight_active()
            xl = self.ax.get_xlim()
            self._draw_overview(xl[0], xl[1])
            self._draw_emg_panel(xl[0], xl[1])
            self._update_quality_label(self.idx)
            self._zoom_owner = (self.idx, True)
            self.canvas.draw_idle()
            return

        # ══════════════════════════════════════════════════════════════════════
        # BRANCH D — Normal twitch view (default)
        # ══════════════════════════════════════════════════════════════════════
        win_left  = max(0.0, cen - TWITCH_PRE_S)
        win_right = min(self.t[-1], cen + TWITCH_POST_S)
        s0 = max(0, int(win_left  * self.fs))
        s1 = min(len(self.sig), int(win_right * self.fs))

        self.ax.plot(self.t[s0:s1], self.sig[s0:s1], label='Torque')
        self.ax.axvline(cen, color='grey', ls='--', label='Stim')

        self.render_twitch_overlays(self.ax, self.idx)

        seg = self.sig[s0:s1]
        _autoscale(self.ax, seg, win_left, win_right)

        pos2 = lst.tolist().index(self.idx) + 1
        self.ax.set(
            xlabel='Time (s)', ylabel='Torque (Nm)',
            title=f'{self.cur}  trial {pos2}/{len(lst)}  @ {cen:.3f} s'
                  f'{angle_str}{invalid_str}',
        )

        if self._keep_zoom(preserve):
            self.ax.set_xlim(self.saved_xlim)
            self.ax.set_ylim(self.saved_ylim)

        _leg(self.ax)
        self._contraction_badge(self.ax)
        self._highlight_active()
        xl = self.ax.get_xlim()
        self._draw_overview(xl[0], xl[1])
        self._draw_emg_panel(xl[0], xl[1])
        self._update_quality_label(self.idx)
        self._zoom_owner = (self.idx, False)
        self.canvas.draw_idle()

    def _keep_zoom(self, preserve):
        """Restore the saved zoom only onto the trial and view it was taken
        from: a zoom on a twitch must not carry into the MVC view."""
        return bool(preserve and self.saved_xlim and self.saved_ylim
                    and getattr(self, '_zoom_owner', None) == (self.idx, self.view_mvc))

    # ── Finish / close ───────────────────────────────────────────────────────

    def _finish(self):
        """Called by 'Save & Finish' button — delegate to on_finish callback."""
        if self.on_finish:
            self.on_finish(self)
        else:
            self.window.destroy()

    def _on_close(self):
        """Window X button — auto-save session then close."""
        if self.on_finish:
            self.on_finish(self)
        else:
            self.window.destroy()


# ── Axis helpers ─────────────────────────────────────────────────────────────

def _autoscale(ax, seg, win_left, win_right):
    """Set x/y limits with a small margin."""
    ax.set_xlim(win_left, win_right)
    if len(seg):
        ymin, ymax = float(seg.min()), float(seg.max())
        mrg = 0.05 * (ymax - ymin) if ymax > ymin else 1.0
        ax.set_ylim(ymin - mrg, ymax + mrg)


def _leg(ax):
    handles, labels = ax.get_legend_handles_labels()
    uniq = OrderedDict(zip(labels, handles))
    ax.legend(uniq.values(), uniq.keys(),
              fontsize=8, loc='upper left',
              bbox_to_anchor=(1.02, 1))
