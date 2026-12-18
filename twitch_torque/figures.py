"""
twitch_torque.figures
~~~~~~~~~~~~~~~~~~~~~
Per-trial PNG figures written beside each trials CSV: one MVC figure for
each stimulated MVC and one twitch figure for each marked twitch.

The overlays are drawn by the inspector's own render_* methods, so a figure
shows exactly what the analyst saw. Figures are plain matplotlib Figures
rendered by Agg, not pyplot: no GUI window or Tk interpreter is created, and
nothing is left registered with pyplot afterwards.
"""

from __future__ import annotations
import os
from collections import OrderedDict

import numpy as np
from matplotlib.figure import Figure

# Window around each stimulus, matching the inspector's view.
TWITCH_PRE_S     = 0.5
TWITCH_POST_S    = 2.0
MVC_PAD_S        = 6.0
FIG_RIGHT_MARGIN = 0.75


def write_pngs(inspector, df, figures_dir, base_name, stamp=""):
    """Render and save one MVC + one twitch PNG per trial. Returns the
    paths written. *stamp* (version, time, analyst) is printed in each
    figure's corner, with whether the trial's marks were confirmed, so a
    figure seen on its own still says where it came from."""
    from .provenance import unconfirmed_names
    written = []
    known = bool(getattr(inspector, 'audit_known', False))

    def _stamp(fig, i):
        if not stamp:
            return
        unc = unconfirmed_names(inspector, i) if known else None
        note = ('marks: not recorded' if unc is None else
                'marks: confirmed' if not unc else
                'UNCONFIRMED auto marks: ' + ', '.join(unc))
        # Below the axis label; savefig's tight box grows to include it.
        fig.text(0.01, -0.02, f'{stamp}  ·  {note}', fontsize=6,
                 color='#b26b00' if unc else 'dimgray', ha='left', va='top')

    sig    = inspector.sig
    fs     = inspector.fs
    times  = inspector.times
    t_full = np.arange(len(sig)) / fs
    rows   = df.to_dict('records')

    for i in range(len(times)):
        # Windows are on the torque trace's clock, as in the inspector.
        stim_t      = inspector.stim_on_signal_clock(i)
        row         = rows[i]
        va_pct      = row.get('VA_percent', np.nan)
        flag        = row.get('MVC_Submaximal_Flag', '')
        plateau_warn = row.get('Plateau_Warning', '')

        # ── MVC figure ───────────────────────────────────────────────────────
        if i in inspector.mvc_onsets:
            fig1 = Figure(figsize=(8, 4))
            ax1 = fig1.subplots()
            fig1.subplots_adjust(right=FIG_RIGHT_MARGIN)
            wl = max(0.0, stim_t - MVC_PAD_S)
            wr = min(t_full[-1], stim_t + MVC_PAD_S)
            s0, s1 = int(wl * fs), min(len(sig), int(wr * fs))
            ax1.plot(t_full[s0:s1], sig[s0:s1], label='Torque')
            inspector.render_mvc_overlays(ax1, i, va_pct=va_pct,
                                          flag=flag, plateau_warn=plateau_warn)
            seg = sig[s0:s1]
            mrg = 0.05 * (seg.max() - seg.min()) if seg.max() > seg.min() else 1
            ax1.set_xlim(wl, wr)
            ax1.set_ylim(seg.min() - mrg, seg.max() + mrg)
            flag_str = '  ⚠ SUBMAXIMAL' if flag == 'FLAG' else ''
            va_str   = f'  VA={va_pct:.1f}%' if not np.isnan(va_pct) else ''
            ax1.set(xlabel='Time (s)', ylabel='Torque (Nm)',
                    title=f'MVC Trial {i + 1}{va_str}{flag_str}')
            _leg_fig(ax1)
            _stamp(fig1, i)
            out = os.path.join(figures_dir, f"{base_name}_trial_{i + 1:03d}_MVC.png")
            fig1.savefig(out, dpi=150, bbox_inches='tight')
            written.append(out)

        # ── Twitch figure ─────────────────────────────────────────────────────
        on  = inspector.onsets.get(i)
        off = inspector.offsets.get(i)
        if on is None and off is None:
            continue

        fig2 = Figure(figsize=(8, 4))
        ax2 = fig2.subplots()
        fig2.subplots_adjust(right=FIG_RIGHT_MARGIN)
        wl = max(0.0, stim_t - TWITCH_PRE_S)
        wr = min(t_full[-1], stim_t + TWITCH_POST_S)
        s0, s1 = int(wl * fs), min(len(sig), int(wr * fs))
        ax2.plot(t_full[s0:s1], sig[s0:s1], label='Torque')
        inspector.render_twitch_overlays(ax2, i)
        seg = sig[s0:s1]
        mrg = 0.05 * (seg.max() - seg.min()) if seg.max() > seg.min() else 1
        ax2.set_xlim(wl, wr)
        ax2.set_ylim(seg.min() - mrg, seg.max() + mrg)
        ax2.set(xlabel='Time (s)', ylabel='Torque (Nm)',
                title=f'{inspector.codes[i]} twitch {i + 1} @ {times[i]:.3f}s')
        _leg_fig(ax2)
        _stamp(fig2, i)
        out = os.path.join(figures_dir, f"{base_name}_trial_{i + 1:03d}_twitch.png")
        fig2.savefig(out, dpi=150, bbox_inches='tight')
        written.append(out)
    return written


def _leg_fig(ax):
    handles, labels = ax.get_legend_handles_labels()
    uniq = OrderedDict(zip(labels, handles))
    ax.legend(uniq.values(), uniq.keys(),
              fontsize=8, loc='upper left', bbox_to_anchor=(1.02, 1))
