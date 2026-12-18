"""
twitch_torque.metrics
~~~~~~~~~~~~~~~~~~~~~
All twitch metric calculation logic, extracted from the original
monolithic script so it can be tested and reused independently.
"""

from __future__ import annotations
import numpy as np

# np.trapezoid was introduced in NumPy 2.0 (replaces np.trapz which was
# removed in 2.0).  Use whichever is available.
_trapezoid = getattr(np, 'trapezoid', None) or getattr(np, 'trapz', None)

# ── Config (mirrors original script constants) ────────────────────────────────
RFD_WINDOWS_MS = [30, 50, 100, 150, 200]

METRIC_DEFINITIONS = """
Onset
  Absolute time (s) of the twitch torque onset.

Offset
  Absolute time (s) of the twitch torque offset.

MVC_Onset
  Absolute time (s) of the MVC onset.

MVC_Offset
  Absolute time (s) of the MVC offset.

JointAngle
  User-defined label for the joint angle at which the trial was performed
  (e.g. "60deg", "90deg"). Submaximal effort comparisons are made within
  the same joint angle group.

Trial_Invalid
  'INVALID' if the trial was manually flagged as invalid; blank otherwise.

PreMVCPeak
  Maximum torque value during the MVC before the superimposed stimulation
  (baseline-corrected).

MVC_RTD (MVC Rate of Torque Development)
  The steepest slope (Δtorque/Δtime) on the rising limb of the MVC,
  computed from MVC_Onset to the pre-stimulus peak.

Plateau_Warning
  Non-empty when the mean torque in the last 200 ms before stimulation is
  below 90% of PreMVCPeak, suggesting the stimulus was not delivered at the
  MVC plateau.

PostMVCPeak
  Maximum torque value during the MVC after the superimposed stimulation.

Baseline
  Mean torque over a pre-onset window. 50 ms for superimposed twitches;
  1000 ms for resting twitches.

Peak
  Maximum of (torque − baseline) between onset and offset.

PeakTime
  Absolute time (s) of the Peak.

TTP (Time to Peak)
  PeakTime − onset time (s).

RFD_Peak_Slope (Peak Rate of Force Development)
  Steepest instantaneous slope on the rising phase: max d(torque)/dt (Nm/s).

EMD (Electromechanical Delay)
  Latency from the stimulus to the marked onset (s), corrected for the
  torque channel's start time within the recording.

AUC (Area Under the Curve)
  Integral of (torque − baseline) from onset to offset (Nm·s).

HalfRel (Half-Relaxation Time)
  Time from Peak until torque falls to 50% of Peak on the falling limb (s).

FullRel (Full-Relaxation Time)
  Time from Peak until torque falls to 5% of Peak on the falling limb (s).

FWHM_start / FWHM_end
  Half-peak crossings on the rising (start) and falling (end) limbs.

FWHM (Full Width at Half Maximum)
  FWHM_end − FWHM_start (s).

TtFWHM (Time to FWHM on the ascending limb)
  FWHM_start − onset time (s).

RFD_0_Xms — Cumulative RFD (onset to X ms)
  Mean slope from onset to onset+X ms:
  (torque_at_Xms − torque_at_onset) / (X/1000).
  Blank when onset+X ms falls after the peak, so every reported value is a
  rate of rise (a window reaching into relaxation is not shortened to the
  peak).
  Columns: RFD_0_30ms, RFD_0_50ms, RFD_0_100ms, RFD_0_150ms, RFD_0_200ms.

RFD_A_Bms — Segmental RFD (epoch A ms to B ms)
  Mean slope within a specific epoch. Blank unless B ms is at or before
  the peak.
  Columns: RFD_30_50ms, RFD_50_100ms, RFD_100_150ms, RFD_150_200ms.

VA_percent (Voluntary Activation)
  VA (%) = (1 − SIT / RTT) × 100  (interpolated twitch technique).

MVC_Submaximal_Flag
  'FLAG' if PreMVCPeak < 90% of the highest PreMVCPeak at the same joint
  angle, 'OK' otherwise.
"""

# ── Column ordering used in CSV export ───────────────────────────────────────
def _rfd_cols():
    cumul = [f'RFD_0_{w}ms' for w in RFD_WINDOWS_MS]
    seg   = [f'RFD_{a}_{b}ms'
             for a, b in zip([0] + RFD_WINDOWS_MS[:-1], RFD_WINDOWS_MS)
             if a > 0]
    return ['RFD_Peak_Slope'] + cumul + seg

CSV_COLUMN_ORDER = [
    'Index', 'StimTime', 'StimCode',
    'JointAngle', 'Trial_Invalid', 'Overall_Quality',
    'MVC_Onset', 'MVC_Offset', 'PreMVCPeak', 'PostMVCPeak',
    'MVC_RTD', 'Plateau_Warning', 'VA_percent', 'MVC_Submaximal_Flag',
    'Onset', 'Offset',
    'Baseline', 'Peak', 'PeakTime', 'TTP',
    'EMD',
    'HalfRel', 'FullRel',
    'AUC',
    'FWHM_start', 'FWHM_end', 'FWHM', 'TtFWHM',
] + _rfd_cols()

UNIT_MAP = {
    'StimTime':    'StimTime (s)',
    'MVC_Onset':   'MVC_Onset (s)',
    'MVC_Offset':  'MVC_Offset (s)',
    'Onset':       'Onset (s)',
    'Offset':      'Offset (s)',
    'PeakTime':    'PeakTime (s)',
    'TTP':         'TTP (s)',
    'EMD':         'EMD (s)',
    'HalfRel':     'HalfRel (s)',
    'FullRel':     'FullRel (s)',
    'FWHM_start':  'FWHM_start (s)',
    'FWHM_end':    'FWHM_end (s)',
    'FWHM':        'FWHM (s)',
    'TtFWHM':      'TtFWHM (s)',
    'PreMVCPeak':  'PreMVCPeak (Nm)',
    'PostMVCPeak': 'PostMVCPeak (Nm)',
    'Baseline':    'Baseline (Nm)',
    'Peak':        'Peak (Nm)',
    'AUC':         'AUC (Nm·s)',
    'MVC_RTD':        'MVC_RTD (Nm/s)',
    'RFD_Peak_Slope': 'RFD_Peak_Slope (Nm/s)',
    'VA_percent':  'VA_percent (%)',
    **{c: f'{c} (Nm/s)' for c in _rfd_cols() if c != 'RFD_Peak_Slope'},
}


def _nan_dict() -> dict:
    d = dict(
        Peak=np.nan, TTP=np.nan, HalfRel=np.nan, FullRel=np.nan,
        AUC=np.nan, RFD_Peak_Slope=np.nan, EMD=np.nan, PeakTime=np.nan,
        Baseline=np.nan, FWHM_start=np.nan, FWHM_end=np.nan,
        FWHM=np.nan, TtFWHM=np.nan,
    )
    for w in RFD_WINDOWS_MS:
        d[f'RFD_0_{w}ms'] = np.nan
    for a, b in zip([0] + RFD_WINDOWS_MS[:-1], RFD_WINDOWS_MS):
        if a > 0:
            d[f'RFD_{a}_{b}ms'] = np.nan
    return d


def calc_metrics(sig: np.ndarray, fs: float, on_t, off_t, stim_t: float,
                 is_superimposed: bool = False, chan_t0: float = 0.0) -> dict:
    """
    Compute all twitch metrics for one trial.

    Parameters
    ----------
    sig            : full signal array
    fs             : sampling rate (Hz)
    on_t, off_t    : onset / offset times (s); None → return NaN dict
    stim_t         : stimulus time (s), on the event-time clock
    is_superimposed: use 50 ms baseline window (True) or 1000 ms (False)
    chan_t0        : start time of *sig*'s channel on the event-time clock
                     (s). Sample k of *sig* is at chan_t0 + k/fs, while
                     on_t/off_t are in the signal's own k/fs time, so EMD
                     adds this offset (0.1 ms for RawTorque in a 6-channel
                     5 kHz Spike2 file).

    Returns
    -------
    dict of metric name → float value
    """
    if on_t is None or off_t is None:
        return _nan_dict()

    i0, i1 = int(on_t * fs), int(off_t * fs)
    if i1 <= i0 or i1 >= len(sig):
        return _nan_dict()

    # 1) Baseline
    pre_s       = 0.050 if is_superimposed else 1.000
    base_start  = max(0, i0 - int(pre_s * fs))
    baseline    = float(np.mean(sig[base_start:i0]))

    # 2) Baseline-corrected segment
    seg   = sig[i0:i1] - baseline
    t_seg = np.arange(i0, i1) / fs

    # 3) Peak
    peak   = float(seg.max())
    pk_idx = int(seg.argmax())
    pk_t   = t_seg[pk_idx]

    # 4) Half-relax
    half_idx = np.argmax(seg[pk_idx:] <= peak / 2)
    half_rel = half_idx / fs if half_idx > 0 else np.nan

    # 5) Full-relax
    full_idx = np.argmax(seg[pk_idx:] <= 0.05 * peak)
    full_rel = full_idx / fs if full_idx > 0 else np.nan

    # 6) AUC
    auc = float(_trapezoid(seg, dx=1 / fs))

    # 7) RFD_Peak_Slope
    if pk_idx > 0:
        rfd_peak_slope = float(np.max(np.gradient(seg[: pk_idx + 1], 1 / fs)))
    else:
        rfd_peak_slope = np.nan

    # 8) EMD, with onset and stimulus on the same clock
    emd = on_t + chan_t0 - stim_t

    # 9) FWHM
    half_height = peak / 2.0
    left_idx = right_idx = None
    for j in range(pk_idx, -1, -1):
        if seg[j] <= half_height:
            left_idx = j
            break
    for j in range(pk_idx, len(seg)):
        if seg[j] <= half_height:
            right_idx = j
            break

    if left_idx is not None and right_idx is not None:
        fwhm_start_t = t_seg[left_idx]
        fwhm_end_t   = t_seg[right_idx]
        fwhm         = fwhm_end_t - fwhm_start_t
        tt_fwhm      = fwhm_start_t - on_t
    else:
        fwhm_start_t = fwhm_end_t = fwhm = tt_fwhm = np.nan

    # 10) Cumulative RFD windows: torque change from onset to onset + X ms,
    #     divided by X. A window is reported only when it ends on or before
    #     the peak, so the value is a rate of RISE; a window reaching past
    #     the peak is left blank rather than cut short at the peak, which
    #     used to give 0-100, 0-150 and 0-200 ms the same number.
    rfd_cumulative = {}
    for w_ms in RFD_WINDOWS_MS:
        end_idx = int(round(w_ms / 1000 * fs))
        if 0 < end_idx <= pk_idx:
            rfd_cumulative[f'RFD_0_{w_ms}ms'] = float(
                (seg[end_idx] - seg[0]) / (end_idx / fs))
        else:
            rfd_cumulative[f'RFD_0_{w_ms}ms'] = np.nan

    # 11) Segmental RFD: mean slope from A to B ms after onset, under the
    #     same rule (blank unless the whole segment is on the rising limb).
    rfd_segmental = {}
    breakpoints = [0] + RFD_WINDOWS_MS
    for a_ms, b_ms in zip(breakpoints[:-1], breakpoints[1:]):
        if a_ms == 0:
            continue
        a_idx = int(round(a_ms / 1000 * fs))
        b_idx = int(round(b_ms / 1000 * fs))
        if 0 <= a_idx < b_idx <= pk_idx:
            rfd_segmental[f'RFD_{a_ms}_{b_ms}ms'] = float(
                (seg[b_idx] - seg[a_idx]) / ((b_idx - a_idx) / fs))
        else:
            rfd_segmental[f'RFD_{a_ms}_{b_ms}ms'] = np.nan

    return dict(
        Peak=peak,
        TTP=pk_t - on_t,
        HalfRel=half_rel,
        FullRel=full_rel,
        AUC=auc,
        RFD_Peak_Slope=rfd_peak_slope,
        EMD=emd,
        PeakTime=pk_t,
        Baseline=baseline,
        FWHM_start=fwhm_start_t,
        FWHM_end=fwhm_end_t,
        FWHM=fwhm,
        TtFWHM=tt_fwhm,
        **rfd_cumulative,
        **rfd_segmental,
    )
