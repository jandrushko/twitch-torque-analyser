"""
twitch_torque.filter_preview
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Standalone filter-design preview popup.

Notch + band-pass filter designer with a live frequency-response plot and a
before/after snippet. The filter itself comes from filters.py, so what is
previewed is exactly what the app, inspector and re-run apply. Settings
that cannot be built are shown as an error and cannot be accepted.

Returns (filter_fn, settings_dict) or (None, None) on cancel.
"""

from __future__ import annotations
import numpy as np
import tkinter as tk
from tkinter import ttk
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from scipy.signal import freqz

from .filters import (DEFAULT_FILTER_SETTINGS, FilterSettingsError,
                      build_filter_fn, design)


def _pick_preview_window(sig, fs, stim_times, half_s=5.0):
    half          = int(half_s * fs)
    best_idx      = 0
    best_excursion = -np.inf
    for t in stim_times:
        c  = int(t * fs)
        s0 = max(0, c - half)
        s1 = min(len(sig), c + half)
        if s1 <= s0:
            continue
        chunk     = sig[s0:s1]
        baseline  = float(np.median(chunk[:max(1, int(0.5 * fs))]))
        excursion = float(np.max(np.abs(chunk - baseline)))
        if excursion > best_excursion:
            best_excursion = excursion
            best_idx       = c
    s0 = max(0, best_idx - half)
    s1 = min(len(sig), best_idx + half)
    return np.arange(s0, s1) / fs, sig[s0:s1].copy()


def preview_and_choose_filter(parent, sig, fs, stim_times=None, initial=None):
    """
    Show the filter-design popup, starting from *initial* (the settings in
    force) or, failing that, DEFAULT_FILTER_SETTINGS.

    Returns
    -------
    (filter_fn, settings) on acceptance,  or  (None, None) on cancel.
    filter_fn : callable y → y_filtered
    settings  : dict of chosen parameters
    """
    nyq      = fs / 2
    filt_fn  = None
    settings = None

    # Representative snippet
    if stim_times is not None and len(stim_times):
        t_snip, y_snip = _pick_preview_window(sig, fs, stim_times)
    else:
        n      = min(len(sig), int(10.0 * fs))
        y_snip = sig[:n].copy()
        t_snip = np.arange(n) / fs

    start = dict(DEFAULT_FILTER_SETTINGS)
    start.update(initial or {})
    opts = dict(
        hp    = tk.DoubleVar(value=float(start['hp'])),
        lp    = tk.DoubleVar(value=float(start['lp'])),
        bp_ord= tk.IntVar(value=int(start['bp_ord'])),
        notch = tk.BooleanVar(value=bool(start['notch'])),
        nf    = tk.DoubleVar(value=float(start['nf'])),
        nq    = tk.DoubleVar(value=float(start['nq'])),
    )

    win = tk.Toplevel(parent)
    win.title("Filter preview")
    win.grab_set()

    # ── Controls ─────────────────────────────────────────────────────────────
    frm = ttk.Frame(win)
    frm.pack(padx=8, pady=6, fill='x')

    ttk.Checkbutton(frm, text="Notch", variable=opts['notch']).grid(
        row=0, column=0, sticky='w')
    ttk.Label(frm, text="f₀ (Hz)").grid(row=0, column=1)
    ttk.Entry(frm, width=6, textvariable=opts['nf']).grid(row=0, column=2)
    ttk.Label(frm, text="  Q").grid(row=0, column=3)
    ttk.Entry(frm, width=6, textvariable=opts['nq']).grid(row=0, column=4)

    ttk.Label(frm, text="HP (Hz)").grid(row=1, column=0, sticky='w', pady=4)
    ttk.Entry(frm, width=6, textvariable=opts['hp']).grid(row=1, column=1)
    ttk.Label(frm, text="   LP (Hz)").grid(row=1, column=2)
    ttk.Entry(frm, width=6, textvariable=opts['lp']).grid(row=1, column=3)
    ttk.Label(frm, text="   Order").grid(row=1, column=4)
    ttk.Entry(frm, width=4, textvariable=opts['bp_ord']).grid(row=1, column=5)

    # ── Preview figure ────────────────────────────────────────────────────────
    fig = Figure(figsize=(9, 3.5))
    ax_mag, ax_seg = fig.subplots(1, 2)
    canvas = FigureCanvasTkAgg(fig, master=win)
    canvas.get_tk_widget().pack(fill='both', expand=True, padx=8, pady=4)

    _redraw_after_id = [None]

    err_lbl = ttk.Label(win, text="", foreground="#c62828")
    err_lbl.pack(padx=8, anchor='w')

    def current_settings():
        """The settings as typed; raises FilterSettingsError if a box does
        not hold a number."""
        try:
            return {k: v.get() for k, v in opts.items()}
        except (tk.TclError, ValueError):
            raise FilterSettingsError("every box must hold a number")

    def _do_redraw():
        try:
            ba_all = design(current_settings(), fs)
            err_lbl.config(text="")
            use_btn.state(['!disabled'])
        except FilterSettingsError as exc:
            ba_all = None
            err_lbl.config(text=f"Cannot build this filter: {exc}")
            use_btn.state(['disabled'])

        # frequency response
        ax_mag.cla()
        if ba_all is not None:
            w = np.logspace(0, np.log10(nyq - 1), 1024)
            h = np.ones(len(w), dtype=complex)
            for b, a in ba_all:
                _, h_step = freqz(b, a, worN=w, fs=fs)
                h *= h_step
            ax_mag.semilogx(w, 20 * np.log10(np.maximum(np.abs(h), 1e-6)))
        ax_mag.set(title="Magnitude (dB)", ylabel="dB", xlim=(1, nyq))
        ax_mag.grid(ls=':')

        # before / after snippet
        ax_seg.cla()
        ax_seg.plot(t_snip, y_snip, lw=0.5, label='raw', color='steelblue')
        if ba_all:
            fn = build_filter_fn(current_settings(), fs)
            ax_seg.plot(t_snip, fn(y_snip), lw=0.8, label='filtered', color='tomato')
        ax_seg.set_xlim(t_snip[0], t_snip[-1])
        ax_seg.set(xlabel="Time (s)", title="Signal preview")
        ax_seg.legend(frameon=False, fontsize=8)
        fig.tight_layout()
        canvas.draw_idle()

    def redraw(*_):
        if _redraw_after_id[0] is not None:
            win.after_cancel(_redraw_after_id[0])
        _redraw_after_id[0] = win.after(300, _do_redraw)

    # ── Buttons ───────────────────────────────────────────────────────────────
    btn_frame = ttk.Frame(win)
    btn_frame.pack(pady=6)

    def _accept():
        nonlocal filt_fn, settings
        try:
            chosen = current_settings()
            fn = build_filter_fn(chosen, fs)
        except FilterSettingsError as exc:
            err_lbl.config(text=f"Cannot build this filter: {exc}")
            return
        filt_fn, settings = fn, chosen
        win.destroy()

    def _cancel():
        nonlocal filt_fn, settings
        filt_fn  = None
        settings = None
        win.destroy()

    use_btn = ttk.Button(btn_frame, text="Use filter", command=_accept)
    use_btn.pack(side='left', padx=10)
    ttk.Button(btn_frame, text="No filter / Cancel",
               command=_cancel).pack(side='left')

    for v in opts.values():
        v.trace_add('write', redraw)
    _do_redraw()

    parent.wait_window(win)
    return filt_fn, settings
