"""
twitch_torque.overlays
~~~~~~~~~~~~~~~~~~~~~~
Drawing the marks and metrics onto a torque plot, shared by the inspector
(on screen) and the headless update (PNG figures), so a figure rebuilt from
a saved session is drawn by the same code as the one the analyst saw.

Needs from its host: sig, fs, t, times, chan_t0, onsets, offsets,
mvc_onsets, mvc_offsets, metrics and (optionally) provisional.
"""

from __future__ import annotations
import numpy as np

from .metrics import calc_metrics, RFD_WINDOWS_MS


class OverlayMixin:

    def stim_on_signal_clock(self, i) -> float:
        """Stimulus *i* in signal time (the torque trace's own clock).

        Event times are on the recording's event clock; a Spike2 channel can
        start later than that (here by 0.1 ms). Marks, plotting and sample
        indices all use the signal clock; metrics take the event time plus
        chan_t0 and convert themselves.
        """
        return float(self.times[i]) - float(getattr(self, "chan_t0", 0.0))

    def is_provisional(self, i, name) -> bool:
        return (i, name) in getattr(self, "provisional", ())


    def render_twitch_overlays(self, ax, i):
        """Draw twitch onset/offset, peak, relax, AUC, FWHM, RFD onto *ax*."""
        stim_t = self.times[i]
        on     = self.onsets.get(i)
        off    = self.offsets.get(i)

        ax.axvline(self.stim_on_signal_clock(i), color='grey', ls='--', label='Stim')
        # Provisional marks are dotted: a starting position, not an answer.
        _on_ls  = ':' if self.is_provisional(i, 'onsets')  else '-.'
        _off_ls = ':' if self.is_provisional(i, 'offsets') else '-.'
        if on  is not None: ax.axvline(on,  color='green', ls=_on_ls,  label='Onset')
        if off is not None: ax.axvline(off, color='red',   ls=_off_ls, label='Offset')

        if on is not None and off is not None:
            m = calc_metrics(self.sig, self.fs, on, off, stim_t,
                             is_superimposed=(i in self.mvc_onsets),
                             chan_t0=self.chan_t0)
            self.metrics[i] = m

            ax.scatter(m['PeakTime'], m['Baseline'] + m['Peak'],
                       color='magenta', zorder=3, label='Peak')
            # TTP arrow
            ax.annotate('', xy=(m['PeakTime'], m['Baseline']),
                        xytext=(on, m['Baseline']),
                        arrowprops=dict(arrowstyle='<->', color='magenta'))
            # Half-relax
            if not np.isnan(m['HalfRel']):
                ht = m['PeakTime'] + m['HalfRel']
                hy = m['Baseline'] + m['Peak'] / 2
                ax.annotate('', xy=(ht, hy), xytext=(m['PeakTime'], hy),
                            arrowprops=dict(arrowstyle='<->', color='orange'))
                ax.plot([], [], color='orange', ls='-', label='½-Relax')
            # Full-relax
            if not np.isnan(m['FullRel']):
                ax.axvline(m['PeakTime'] + m['FullRel'],
                           color='brown', ls=':', label='Full-Relax')
            # AUC shading
            tt   = np.linspace(on, off, 200)
            vals = np.interp(tt, self.t, self.sig)
            ax.fill_between(tt, m['Baseline'], vals,
                            alpha=0.15, color='grey', label='AUC')
            # FWHM
            if not np.isnan(m.get('FWHM_start', np.nan)):
                ax.axvline(m['FWHM_start'], color='purple', ls='--',
                           label='FWHM Start')
            if not np.isnan(m.get('FWHM_end', np.nan)):
                ax.axvline(m['FWHM_end'],   color='purple', ls='--',
                           label='FWHM End')
            # RFD slope lines
            rfd_colours = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd']
            for w_ms, colour in zip(RFD_WINDOWS_MS, rfd_colours):
                key = f'RFD_0_{w_ms}ms'
                rv  = m.get(key, np.nan)
                if not np.isnan(rv):
                    w_s = min(w_ms / 1000, m['TTP'])
                    ax.plot([on, on + w_s],
                            [m['Baseline'], m['Baseline'] + rv * w_s],
                            color=colour, lw=1.5, ls='--',
                            label=f'RFD 0–{w_ms}ms')
                    ax.scatter(on + w_s, m['Baseline'] + rv * w_s,
                               color=colour, s=20, zorder=4)

    def render_mvc_overlays(self, ax, i, va_pct=np.nan, flag='',
                            plateau_warn=''):
        """Draw MVC onset/offset, pre/post peaks, VA annotation."""
        stim_t = self.stim_on_signal_clock(i)
        ax.axvline(stim_t, color='grey', ls='--', label='Stim')
        if i not in self.mvc_onsets:
            return
        on_t  = self.mvc_onsets[i]
        off_t = self.mvc_offsets.get(i)
        ax.axvline(on_t, color='green', ls=(':' if self.is_provisional(i, 'mvc_onsets') else '--'),
                   label='MVC Onset')
        if off_t is not None:
            ax.axvline(off_t, color='red',
                       ls=(':' if self.is_provisional(i, 'mvc_offsets') else '--'),
                       label='MVC Offset')

        i_on  = int(on_t  * self.fs)
        i_sti = int(stim_t * self.fs)
        bl_s  = max(0, i_on - int(0.100 * self.fs))
        mvc_bl = float(np.mean(self.sig[bl_s:i_on]))

        pre_val = post_val = np.nan
        if i_sti > i_on:
            pre_seg = self.sig[i_on:i_sti]
            t_pre   = (i_on + int(np.argmax(pre_seg))) / self.fs
            pre_val = float(pre_seg.max())
            ax.scatter(t_pre, pre_val, color='magenta', zorder=3,
                       label='PreStimPeak')
        if off_t is not None and int(off_t * self.fs) > i_sti:
            post_seg = self.sig[i_sti:int(off_t * self.fs)]
            t_post   = (i_sti + int(np.argmax(post_seg))) / self.fs
            post_val = float(post_seg.max())
            ax.scatter(t_post, post_val, color='orange', zorder=3,
                       label='PostStimPeak')

        lines = []
        if not np.isnan(va_pct):
            lines.append(f'VA = {va_pct:.1f}%')
        pc = pre_val  - mvc_bl if not np.isnan(pre_val)  else np.nan
        po = post_val - mvc_bl if not np.isnan(post_val) else np.nan
        if not np.isnan(pc):  lines.append(f'PreStimPeak = {pc:.1f} Nm')
        if not np.isnan(po):  lines.append(f'PostStimPeak = {po:.1f} Nm')
        if flag == 'FLAG':     lines.append('⚠ Submaximal effort')
        if plateau_warn:       lines.append(plateau_warn)
        any_warn = (flag == 'FLAG') or bool(plateau_warn)
        if lines:
            ax.text(0.02, 0.97, '\n'.join(lines),
                    transform=ax.transAxes, fontsize=9, va='top',
                    color='red' if any_warn else 'black',
                    bbox=dict(boxstyle='round,pad=0.3', fc='white', alpha=0.7))
