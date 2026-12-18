"""
twitch_torque.exporter_va_v2
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The exporter: builds the per-trial results table from a finished inspector
(or a headless SessionReplay) and writes the trials CSV, the shared
definitions file, the provenance log and the per-trial figures.

It is also the single owner of the trial-quality rules (plateau ratio,
submaximal MVC, Overall_Quality). The inspector's live quality label asks
this module rather than keeping its own copy, so the screen and the CSV
cannot disagree about a trial.

Voluntary activation:

  * The control (resting) twitch is the next trial, and the pairing is
    verified: it must exist, not be a stimulated MVC, not be INVALID, and
    follow the MVC within the permitted gap.
  * VA values outside 0-100% are noted in VA_Warning.
  * The plateau ratio is exported as a number (Plateau_Ratio).
  * A plateau-corrected VA is exported (VA_percent_corrected).
  * Audit columns: VA_Control_Index, VA_Control_Gap, T_at_Stim,
    PreTwitch_Slope.

Usage
-----
    from twitch_torque.exporter_va_v2 import build_results_dataframe, write_outputs
    df = build_results_dataframe(inspector)
    write_outputs(inspector, derivatives_root, sub_label)
"""

from __future__ import annotations
import os
import numpy as np
import pandas as pd
from collections import defaultdict

from .metrics import CSV_COLUMN_ORDER, UNIT_MAP, METRIC_DEFINITIONS
from .figures import write_pngs
from . import naming
from .naming import derivatives_base


# ── Submaximal MVC criterion ─────────────────────────────────────────────────
# A stimulated MVC whose PreMVCPeak is below this percentage of the best
# PreMVCPeak at the same joint angle is flagged (MVC_Submaximal_Flag = FLAG,
# which also sets Overall_Quality = FLAG). Read at call time, so the
# Settings dialog's value is the one applied.
VA_SUBMAXIMAL_THRESHOLD = 90.0

# ── Plateau criterion ────────────────────────────────────────────────────────
# Threshold lowered from 0.90 to 0.80. Measured on 510 MVC trials from
# the development dataset, the ratio runs median 0.951, p10 0.815, and 0.90
# would flag 26% of trials while 0.80 flags 9%.
#
# That matters because Plateau_Warning sets Overall_Quality = FLAG, and
# Stage 2 drops flagged trials from the primary group summary. At 0.90 a
# quarter of the data left the headline analysis on an inherited default.
#
# A stimulus landing at 92% of peak is not a failed trial, it is one whose
# SIT needs scaling, which is what VA_percent_corrected does (Strojnik and
# Komi, 1998). Exclusion is for trials the correction cannot rescue, and
# 0.80 is about the bottom decile of this dataset.
PLATEAU_WINDOW_MS = 200
PLATEAU_MIN_RATIO = 0.80


# ── MVC still moving when the superimposed twitch starts ─────────────────────
# SIT is measured against the mean torque in the 50 ms before twitch onset,
# so a contraction that is still rising or falling at the stimulus adds to
# or takes from SIT. PreTwitch_Slope is the slope of a straight line fitted
# to the torque over the PRE_TWITCH_SLOPE_WINDOW_MS before twitch onset.
#
# PreTwitch_VA_Error turns that slope into what it does to VA. A ramp that
# continues through the twitch moves its peak by slope x (time from the
# middle of the 50 ms baseline to the peak), so
#     VA_error = -slope x (PeakTime - Onset + 25 ms) / RTT x 100   (points)
# It is in VA points whatever the muscle or dynamometer: 40 Nm/s is
# negligible on a 150 Nm quadriceps twitch and large on a 5 Nm hand muscle
# twitch, which a limit in Nm/s cannot express. Trials beyond
# PRE_TWITCH_VA_ERROR_LIMIT get a note in VA_Warning. The note does not
# change any number or Overall_Quality.
#
# Why 400 ms and not 50: an MVC plateau wobbles by a few Nm on a time scale
# longer than 50 ms, and a 50 ms fit mostly measured where on that wobble
# the stimulus landed (r = 0.37 with the 400 ms slope; wobble alone gave
# 50 ms slopes near 60 Nm/s). 400 ms averages over the wobble and measures
# whether the contraction itself was still moving.
#
# Why 4 points: the 400 ms slope is itself uncertain. Plateau wobble alone
# gave slopes up to about 23 Nm/s, about 2.8 VA points at the median
# time-to-peak and resting twitch in the development dataset (105 valid superimposed
# twitches). 4 points is clear of that, and flags 10 of them; the earlier
# 40 Nm/s limit flagged 12, 8 of which are among the 10.
PRE_TWITCH_SLOPE_WINDOW_MS = 400
PRE_TWITCH_SLOPE_MIN_MS = 200     # shorter than this cannot average out the wobble
MVC_RISE_SKIP_MS = 300            # the fit starts at least this long after MVC onset
PRE_TWITCH_VA_ERROR_LIMIT = 4.0   # VA points, absolute value
SIT_BASELINE_HALF_S = 0.025       # middle of the 50 ms SIT baseline (metrics.py)


def pre_twitch_slope(sig, fs, onset_t, mvc_onset_t=None):
    """Slope (Nm/s) of a straight line fitted to the torque before *onset_t*.

    The window is PRE_TWITCH_SLOPE_WINDOW_MS long, shortened so it never
    starts within MVC_RISE_SKIP_MS of *mvc_onset_t* (the rise of the
    contraction is not a ramp at the stimulus). NaN when fewer than
    PRE_TWITCH_SLOPE_MIN_MS of plateau are available.
    """
    i0 = int(float(onset_t) * fs)
    start = i0 - int(PRE_TWITCH_SLOPE_WINDOW_MS / 1000 * fs)
    if mvc_onset_t is not None and np.isfinite(mvc_onset_t):
        start = max(start, int((float(mvc_onset_t) + MVC_RISE_SKIP_MS / 1000) * fs))
    start = max(start, 0)
    n = i0 - start
    if n < int(PRE_TWITCH_SLOPE_MIN_MS / 1000 * fs) or i0 > len(sig):
        return np.nan
    pre = np.asarray(sig[start:i0], dtype=float)
    return float(np.polyfit(np.arange(n) / fs, pre, 1)[0])


def _plateau_ratio(sig, fs, mvc_onsets, times, i, chan_t0=0.0):
    """Mean torque over the last PLATEAU_WINDOW_MS before the stimulus,
    divided by the pre-stimulus peak. Both terms are pre-stimulus, so the
    superimposed doublet cannot inflate the denominator.

    *chan_t0* puts the stimulus time on the signal's own clock (see
    metrics.calc_metrics)."""
    if i not in mvc_onsets:
        return np.nan, ''
    stim_t = times[i] - chan_t0
    on_t = mvc_onsets[i]
    i_on = int(on_t * fs)
    i_sti = int(stim_t * fs)
    if i_sti <= i_on:
        return np.nan, ''
    bl_s = max(0, i_on - int(0.100 * fs))
    mvc_bl = float(np.mean(sig[bl_s:i_on])) if i_on > bl_s else 0.0
    pre_peak = float(np.max(sig[i_on:i_sti])) - mvc_bl
    if pre_peak <= 0:
        return np.nan, ''
    win = int(PLATEAU_WINDOW_MS / 1000 * fs)
    plat_s = max(i_on, i_sti - win)
    ratio = (float(np.mean(sig[plat_s:i_sti])) - mvc_bl) / pre_peak
    warn = (f'⚠ STIM NOT ON PLATEAU ({ratio * 100:.0f}% of peak)'
            if ratio < PLATEAU_MIN_RATIO else '')
    return ratio, warn


# ── Tunable parameters ───────────────────────────────────────────────────────

# Permitted delay between MVC OFFSET and the control twitch stimulus.
# Protocol target is 5 s. Bounds set from 145 interpolated MVC trials across
# three participants of the development dataset, where the observed offset-to-control interval ran
# 1.82 to 8.42 s (median 4.66). 1.0-12.0 clears every real trial with margin
# while still catching duplicate triggers (one observed at 0.01 s) and
# pairings that have slipped to a distant event.
VA_CONTROL_GAP_MIN_S = 1.0
VA_CONTROL_GAP_MAX_S = 12.0

# Fallback, used ONLY when MVC_Offset was never marked for that trial. The
# interval is then measured stimulus-to-stimulus, which also contains however
# long the contraction was held after the superimposed stimulus (observed
# 4.27 to 10.06 s in the same sample), so the ceiling must be looser and the
# check is correspondingly weaker.
VA_FALLBACK_GAP_MAX_S = 15.0

# Window (ms) immediately BEFORE the stimulus used to estimate the torque
# level at the instant of stimulation, for the plateau correction.
T_STIM_WINDOW_MS = 10.0

# If True, peak MVC torque for the correction is the larger of the pre-stim
# and post-stim voluntary peaks. If the participant exceeded the pre-stim
# peak after the twitch, the stimulus clearly was not delivered at maximum.
VA_CORR_USE_POST_PEAK = True

# Output location and filenames live in naming.py, because Stage 2's scan,
# the results summary and session discovery all have to agree with them.


# ── Column ordering and units ────────────────────────────────────────────────

_NEW_COLS = [
    'VA_percent_corrected', 'VA_Warning',
    'VA_Control_Index', 'VA_Control_Gap', 'VA_Gap_Reference',
    'T_at_Stim', 'Plateau_Ratio', 'PreTwitch_Slope', 'PreTwitch_VA_Error',
]


#: Per-trial record of what a person checked (see provenance.py).
AUDIT_COLS = ['Marks_Unconfirmed', 'Trial_Viewed']


def _extended_column_order() -> list:
    """CSV_COLUMN_ORDER with the new VA columns inserted after VA_percent."""
    cols = list(CSV_COLUMN_ORDER)
    cols.insert(cols.index('JointAngle') + 1, 'JointPosition')
    k = cols.index('Trial_Invalid') + 1
    cols[k:k] = AUDIT_COLS
    if 'VA_percent' in cols:
        k = cols.index('VA_percent') + 1
        cols[k:k] = _NEW_COLS
    else:
        cols += _NEW_COLS
    return cols


EXT_COLUMN_ORDER = _extended_column_order()

EXT_UNIT_MAP = dict(UNIT_MAP)
EXT_UNIT_MAP.update({
    'VA_percent_corrected': 'VA_percent_corrected (%)',
    'VA_Control_Gap':       'VA_Control_Gap (s)',
    'T_at_Stim':            'T_at_Stim (Nm)',
    'Plateau_Ratio':        'Plateau_Ratio (0-1)',
    'PreTwitch_Slope':      'PreTwitch_Slope (Nm/s)',
    'PreTwitch_VA_Error':   'PreTwitch_VA_Error (VA points)',
    'JointPosition':        'JointPosition (position channel units)',
})


DEFINITIONS_ADDENDUM = """

────────────────────────────────────────────────────────────────────────
ADDITIONAL / REVISED DEFINITIONS (exporter_va_v2)
────────────────────────────────────────────────────────────────────────

VA_percent (Voluntary Activation, uncorrected)
  VA (%) = (1 - SIT / RTT) x 100

  SIT = Peak of the superimposed twitch on trial i (baseline-corrected
        against the 50 ms preceding the marked twitch onset).
  RTT = Peak of the POTENTIATED resting twitch, taken from the NEXT
        stimulus event (i+1).

  The control twitch is only accepted if ALL of the following hold:
    - trial i+1 exists;
    - trial i+1 has no MVC onset marked (i.e. it is a resting twitch);
    - trial i+1 is not flagged INVALID;
    - the interval from MVC OFFSET to the control stimulus falls within
      VA_CONTROL_GAP_MIN_S to VA_CONTROL_GAP_MAX_S (protocol target 5 s).
      Where MVC_Offset was never marked, the interval is measured
      stimulus-to-stimulus instead and only the looser
      VA_FALLBACK_GAP_MAX_S ceiling is applied.
  If any condition fails, VA_percent is blank and VA_Warning states why.

VA_percent_corrected (plateau-corrected VA)
  VA_corr (%) = (1 - SIT x (T_at_Stim / T_peak_MVC) / RTT) x 100

  Corrects for a superimposed stimulus delivered below peak voluntary
  torque. T_peak_MVC is PreMVCPeak, or max(PreMVCPeak, PostMVCPeak) when
  VA_CORR_USE_POST_PEAK is True. The ratio is capped at 1.0.
  Report this alongside, not instead of, the uncorrected value, and state
  which one was used in any manuscript.

T_at_Stim
  Mean torque over the T_STIM_WINDOW_MS immediately before the stimulus,
  baseline-corrected against the 100 ms preceding MVC onset (Nm).

Plateau_Ratio
  Mean torque over the last 200 ms before the stimulus, divided by
  PreMVCPeak (both baseline-corrected). 1.0 = stimulus delivered at the
  pre-stimulus peak. Both terms are pre-stimulus, so the superimposed
  doublet cannot inflate the denominator.

  Plateau_Warning fires below PLATEAU_MIN_RATIO, which is 0.80. That is
  lower than the 0.90 this tool used previously. The warning sets
  Overall_Quality = FLAG, and Stage 2 drops flagged trials from the primary
  group summary, so the threshold is an exclusion criterion and not only a
  note. On 510 MVC trials from this study the ratio ran median 0.951,
  p10 0.815; 0.90 excluded 26% of trials and 0.80 excludes about 9%.

  The reasoning: a stimulus landing at, say, 92% of peak is not a failed
  trial, it is one whose superimposed twitch needs scaling, which is what
  VA_percent_corrected does. Exclusion is reserved for trials the
  correction cannot reasonably rescue.

PreTwitch_Slope (superimposed twitches only)
  Slope of a straight line fitted to the torque over the 400 ms before the
  marked twitch onset (Nm/s), starting no earlier than 300 ms after MVC
  onset. SIT is measured against the mean of the last 50 ms, so a
  contraction still rising (positive) or falling (negative) adds to or
  takes from SIT. 400 ms rather than 50 ms because a short fit follows the
  normal wobble of the plateau instead of the contraction's trend. Blank,
  with a note, when there are fewer than 200 ms of plateau before the
  twitch.

Marks_Unconfirmed
  Marks on this trial that were placed automatically (on arrival, or by
  Auto-detect) and never confirmed by dragging or clicking: any of Onset,
  Offset, MVC_Onset, MVC_Offset, joined by '+'. Blank when every mark was
  confirmed. 'not recorded' for a session saved before version 1.2.0, which
  did not keep track: its marks may or may not have been checked.

Trial_Viewed
  'yes' if the trial was shown on screen at any point while it was being
  marked, 'no' if it never was (its marks, if any, came from Auto-detect
  all), 'not recorded' for a session saved before version 1.2.0.

PROVENANCE AND AUDIT
  Each trials CSV has a <recording>_twitch_torque_provenance.json beside it:
  tool and library versions, date and time (with UTC offset), analyst, mode
  (interactive, or update from an older version), the recording's SHA-256,
  torque channel, polarity, filter, every analysis setting and whether it
  differs from the default, counts of confirmed, unconfirmed and never-
  viewed marks, and the SHA-256 of the trials CSV as written (so a CSV
  edited afterwards can be detected). The session JSON keeps a history of
  every save and update. The Results tab's "Write audit report" collects
  all of this into twitch_torque_audit.csv, one row per recording.

JointPosition
  The position channel (e.g. an isokinetic dynamometer's position output)
  in the 0.5 s before the stimulus: the median, in the channel's own units
  (no volts-to-degrees calibration is applied). Blank when the recording
  has no position channel. Stimuli are grouped by it in the inspector so
  each joint angle label is given per position, not per trial; this column
  lets the grouping be checked from the CSV alone.

PreTwitch_VA_Error (superimposed twitches with a control twitch)
  What that slope does to VA, in VA points, if the contraction kept moving
  through the twitch: -PreTwitch_Slope x (PeakTime - Onset + 0.025 s) /
  RTT x 100. Positive means VA reads high. In VA points so one limit suits
  any muscle. Beyond PRE_TWITCH_VA_ERROR_LIMIT (default 4 points) either
  way, VA_Warning gets a note. No number and not Overall_Quality are
  changed: it is an estimate for judging the trial, not a correction.

VA_Control_Index / VA_Control_Gap / VA_Gap_Reference
  The 1-based trial index used as the control twitch, the measured
  interval preceding it (s), and which landmark that interval was
  measured from ('MVC offset', or 'stim (MVC offset unmarked)').
  Audit columns. The gap is recorded even when the trial is refused,
  so a refusal can be diagnosed from the CSV alone.

VA_Warning
  Non-empty when VA could not be computed, or when it was computed but
  is out of range (<0% or >100%) or the stimulus was off plateau.
"""


def _valid_num(v) -> bool:
    try:
        return v is not None and not np.isnan(float(v))
    except (TypeError, ValueError):
        return False


def build_results_dataframe(inspector) -> pd.DataFrame:
    """
    Construct the metrics DataFrame from a finished TwitchInspectorWindow,
    with verified VA pairing and the plateau correction.
    """
    sig            = inspector.sig
    fs             = inspector.fs
    times          = inspector.times
    codes          = inspector.codes
    onsets         = inspector.onsets
    offsets        = inspector.offsets
    mvc_onsets     = inspector.mvc_onsets
    mvc_offsets    = inspector.mvc_offsets
    metrics        = inspector.metrics
    joint_angles   = inspector.joint_angles
    joint_positions = getattr(inspector, 'joint_positions', {}) or {}
    invalid_trials = inspector.invalid_trials
    # Stimulus times are on the event clock; the signal's sample k is at
    # chan_t0 + k/fs on that clock.
    chan_t0        = float(getattr(inspector, 'chan_t0', 0.0) or 0.0)

    # What was checked. Sessions saved before 1.2.0 did not record it, and
    # their marks then look confirmed when they may not have been: say so.
    from .provenance import unconfirmed_names
    known = bool(getattr(inspector, 'audit_known', False))
    viewed = getattr(inspector, 'viewed', set())

    def _unconfirmed(i):
        if not known:
            return 'not recorded'
        return '+'.join(unconfirmed_names(inspector, i))

    def _viewed(i):
        if i in viewed:
            return 'yes'
        return 'no' if known else 'not recorded'

    rows = []
    for i, stim_t in enumerate(times):
        ratio, plateau_warn = _plateau_ratio(sig, fs, mvc_onsets, times, i,
                                             chan_t0)

        row = {
            'Index':           i + 1,
            'StimTime':        stim_t,
            'StimCode':        codes[i],
            'JointAngle':      joint_angles.get(i, ''),
            'JointPosition':   joint_positions.get(i, np.nan),
            'Trial_Invalid':   'INVALID' if i in invalid_trials else '',
            'Marks_Unconfirmed': _unconfirmed(i),
            'Trial_Viewed':    _viewed(i),
            'Onset':           onsets.get(i,      np.nan),
            'Offset':          offsets.get(i,     np.nan),
            'MVC_Onset':       mvc_onsets.get(i,  np.nan),
            'MVC_Offset':      mvc_offsets.get(i, np.nan),
            'Plateau_Warning': plateau_warn,
            'Plateau_Ratio':   ratio,          # CHANGED: keep the number
        }

        # ── MVC-derived quantities ──────────────────────────────────────────
        m_on = row['MVC_Onset']
        _m_on_valid = _valid_num(m_on)

        if _m_on_valid:
            i_on   = int(float(m_on) * fs)
            i_stim = int((stim_t - chan_t0) * fs)
            bl_s   = max(0, i_on - int(0.100 * fs))
            mvc_bl = float(np.mean(sig[bl_s:i_on])) if i_on > bl_s else 0.0
            seg1   = sig[i_on:i_stim]
            if seg1.size:
                row['PreMVCPeak'] = float(np.max(seg1)) - mvc_bl
                row['MVC_RTD']    = float(np.max(np.gradient(seg1, 1 / fs)))
                # NEW: torque at the instant of stimulation
                w  = max(1, int(T_STIM_WINDOW_MS / 1000 * fs))
                s0 = max(i_on, i_stim - w)
                row['T_at_Stim'] = (float(np.mean(sig[s0:i_stim])) - mvc_bl
                                    if i_stim > s0 else np.nan)
            else:
                row['PreMVCPeak'] = row['MVC_RTD'] = np.nan
                row['T_at_Stim']  = np.nan
        else:
            mvc_bl            = 0.0
            row['PreMVCPeak'] = row['MVC_RTD'] = np.nan
            row['T_at_Stim']  = np.nan

        t_off = row['Offset']
        m_off = row['MVC_Offset']
        if _valid_num(t_off) and _valid_num(m_off):
            seg2 = sig[int(float(t_off) * fs):int(float(m_off) * fs)]
            row['PostMVCPeak'] = (float(np.max(seg2)) - mvc_bl
                                  if seg2.size else np.nan)
        else:
            row['PostMVCPeak'] = np.nan

        row.update(metrics.get(i, {}))
        row['PreTwitch_Slope'] = (
            pre_twitch_slope(sig, fs, row['Onset'], row['MVC_Onset'])
            if _m_on_valid and _valid_num(row['Onset']) else np.nan)
        rows.append(row)

    # ── Voluntary activation (verified pairing) ──────────────────────────────
    n = len(rows)
    for i, row in enumerate(rows):
        row['VA_percent']           = np.nan
        row['VA_percent_corrected'] = np.nan
        row['VA_Control_Index']     = np.nan
        row['VA_Control_Gap']     = np.nan
        row['VA_Gap_Reference']     = ''
        row['VA_Warning']           = ''

        if not _valid_num(row.get('MVC_Onset', np.nan)):
            continue                      # not a stimulated MVC trial

        j = i + 1
        if j >= n:
            row['VA_Warning'] = 'no following twitch'
            continue
        if _valid_num(rows[j].get('MVC_Onset', np.nan)):
            row['VA_Warning'] = 'next stim is an MVC, not a resting twitch'
            continue
        if j in invalid_trials:
            row['VA_Warning'] = 'control twitch flagged INVALID'
            continue

        # Interval to the control twitch. Measured from MVC OFFSET where
        # that mark exists, because that is how the protocol is specified
        # (target 5 s post-contraction). Falls back to stimulus-to-stimulus
        # only when MVC_Offset was never marked.
        m_off = row.get('MVC_Offset', np.nan)
        if _valid_num(m_off):
            gap = float(times[j]) - float(m_off)
            ref = 'MVC offset'
            lo, hi = VA_CONTROL_GAP_MIN_S, VA_CONTROL_GAP_MAX_S
        else:
            gap = float(times[j]) - float(times[i])
            ref = 'stim (MVC offset unmarked)'
            lo, hi = 0.0, VA_FALLBACK_GAP_MAX_S

        row['VA_Control_Gap'] = gap
        row['VA_Gap_Reference'] = ref

        if not (gap > 0 and lo <= gap <= hi):
            row['VA_Warning'] = (f'control twitch {gap:.1f} s after {ref}; '
                                 f'expected {lo:g}-{hi:g} s')
            continue

        sit = metrics.get(i, {}).get('Peak', np.nan)
        rtt = metrics.get(j, {}).get('Peak', np.nan)
        if not (_valid_num(sit) and _valid_num(rtt) and float(rtt) > 0):
            row['VA_Warning'] = 'SIT or RTT missing / non-positive'
            continue

        sit, rtt = float(sit), float(rtt)
        va = (1 - sit / rtt) * 100
        row['VA_percent']       = va
        row['VA_Control_Index'] = j + 1

        # ── Plateau-corrected VA ─────────────────────────────────────────────
        t_stim = row.get('T_at_Stim', np.nan)
        t_peak = row.get('PreMVCPeak', np.nan)
        if VA_CORR_USE_POST_PEAK and _valid_num(row.get('PostMVCPeak')):
            t_peak = (max(float(t_peak), float(row['PostMVCPeak']))
                      if _valid_num(t_peak) else float(row['PostMVCPeak']))
        if _valid_num(t_stim) and _valid_num(t_peak) and float(t_peak) > 0:
            frac = min(1.0, float(t_stim) / float(t_peak))
            row['VA_percent_corrected'] = (1 - sit * frac / rtt) * 100

        # ── Plausibility / quality notes ─────────────────────────────────────
        notes = []
        if va < 0 or va > 100:
            notes.append(f'VA out of range ({va:.1f}%)')
        if row.get('Plateau_Warning'):
            notes.append('stim off plateau')
        slope = row.get('PreTwitch_Slope', np.nan)
        on_t = row.get('Onset', np.nan)
        pk_t = metrics.get(i, {}).get('PeakTime', np.nan)
        if _valid_num(slope) and _valid_num(on_t) and _valid_num(pk_t):
            err = (-float(slope) * (float(pk_t) - float(on_t) + SIT_BASELINE_HALF_S)
                   / rtt * 100)
            row['PreTwitch_VA_Error'] = err
            if abs(err) > PRE_TWITCH_VA_ERROR_LIMIT:
                notes.append(f'MVC moving at {float(slope):.0f} Nm/s before '
                             f'twitch (VA {err:+.1f} points if it continued)')
        elif not _valid_num(slope) and _valid_num(on_t):
            notes.append('stim too soon after MVC onset to check for a ramp')
        if i in invalid_trials:
            notes.append('MVC trial flagged INVALID')
        row['VA_Warning'] = '; '.join(notes)

    # ── Submaximal flag ──────────────────────────────────────────────────────
    angle_valid_pre = defaultdict(list)
    for i, row in enumerate(rows):
        if i in invalid_trials:
            continue
        pre = row.get('PreMVCPeak', np.nan)
        if _valid_num(pre):
            ang = row.get('JointAngle', '') or ''
            angle_valid_pre[ang].append(float(pre))
    max_pre_by_angle = {a: max(v) for a, v in angle_valid_pre.items() if v}

    for row in rows:
        pre = row.get('PreMVCPeak', np.nan)
        ang = row.get('JointAngle', '') or ''
        max_pre = max_pre_by_angle.get(ang, np.nan)
        # max_pre must be > 0, not merely present. A joint-angle group whose
        # best PreMVCPeak is zero (a trial marked with no voluntary torque
        # between MVC onset and the stimulus) divided by zero here and took
        # the whole export down with it.
        if _valid_num(pre) and _valid_num(max_pre) and float(max_pre) > 0:
            pct = 100 * float(pre) / float(max_pre)
            row['MVC_Submaximal_Flag'] = (
                'FLAG' if pct < VA_SUBMAXIMAL_THRESHOLD else 'OK')
        else:
            row['MVC_Submaximal_Flag'] = np.nan

    # ── Overall quality ──────────────────────────────────────────────────────
    for i, row in enumerate(rows):
        if i in invalid_trials:
            row['Overall_Quality'] = 'INVALID'
        elif (row.get('MVC_Submaximal_Flag') == 'FLAG'
              or bool(row.get('Plateau_Warning', ''))):
            row['Overall_Quality'] = 'FLAG'
        else:
            row['Overall_Quality'] = 'OK'

    df = pd.DataFrame(rows)
    extra = [c for c in df.columns if c not in EXT_COLUMN_ORDER]
    df = df.reindex(columns=EXT_COLUMN_ORDER + extra)
    return df


#: One shared copy for the whole study, not one per file.
DEFS_FILENAME = "twitch_torque_metric_definitions.txt"
#: Append-only record of the settings each export actually ran with.
PROVENANCE_LOG = "twitch_torque_export_log.csv"


def write_definitions(derivatives_root: str) -> str:
    """Write/refresh the single shared definitions file.

    The definitions themselves never vary between files, so a copy beside
    every trials CSV was the same text repeated dozens of times.
    """
    from .settings import provenance_text
    base = derivatives_base(derivatives_root)
    os.makedirs(base, exist_ok=True)
    path = os.path.join(base, DEFS_FILENAME)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(METRIC_DEFINITIONS)
        fh.write(DEFINITIONS_ADDENDUM)
        fh.write(provenance_text())
        fh.write(
            "\nThe block above is the CURRENT setting state. Because a\n"
            "shared file is overwritten on every export, it cannot show\n"
            f"what an individual file ran with. {PROVENANCE_LOG} in this\n"
            "folder records that per export, and each recording's\n"
            "_provenance.json carries its own copy.\n")
    return path


def log_export(derivatives_root: str, csv_file: str, n_trials=None,
               record: dict | None = None) -> str:
    """Append one row recording the settings this export ran with, and
    when, by whom, with which version and in which mode.

    Append-only and per export, so changing a threshold part-way through a
    study is visible afterwards rather than being overwritten by whatever
    the settings happened to be at the end. A log started by an older
    version (fewer columns) is widened in place, its old rows kept.
    """
    import csv as _csv
    from .settings import SETTINGS, get as _get
    from .provenance import now_iso, analyst_name
    from .version import TOOL_VERSION
    keys = [s.key for s in SETTINGS if s.affects_analysis]
    rec = record or {}

    base = derivatives_base(derivatives_root)
    os.makedirs(base, exist_ok=True)
    path = os.path.join(base, PROVENANCE_LOG)
    cols = (["exported_at", "tool_version", "mode", "analyst", "trials_csv",
             "n_trials", "recording_sha256"] + keys)
    row = {"exported_at": rec.get("processed_at") or now_iso(),
           "tool_version": TOOL_VERSION,
           "mode": rec.get("mode", "interactive"),
           "analyst": rec.get("analyst", analyst_name()),
           "trials_csv": os.path.relpath(csv_file, base) if csv_file else "",
           "n_trials": n_trials,
           "recording_sha256": (rec.get("recording") or {}).get("sha256", "")}
    for k in keys:
        row[k] = _get(k)

    old_rows, old_cols = [], None
    if os.path.isfile(path):
        # Read by position, not with DictReader: versions before 1.2.0
        # appended rows without checking the header, so a log can hold rows
        # longer than its header (a setting added between versions).
        # DictReader files those extra values under the key None, which no
        # writer accepts, and the export failed at its last step.
        with open(path, newline="", encoding="utf-8-sig") as fh:
            table = [r for r in _csv.reader(fh) if r]
        old_cols = table[0] if table else []
        body = table[1:]
        width = max([len(old_cols)] + [len(r) for r in body])
        # A value beyond the header is kept under a name that says so.
        old_cols = old_cols + [f"unlabelled_{k + 1}"
                               for k in range(width - len(old_cols))]
        if old_cols != cols:
            old_rows = [dict(zip(old_cols, r)) for r in body]
    if old_cols is not None and old_cols != cols:
        # Widen: every old column kept, new ones blank for old rows.
        cols = cols + [c for c in old_cols if c not in cols]
        tmp = path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8-sig") as fh:
            wr = _csv.DictWriter(fh, fieldnames=cols)
            wr.writeheader()
            wr.writerows(old_rows)
        os.replace(tmp, path)
    with open(path, "a", newline="", encoding="utf-8-sig") as fh:
        wr = _csv.DictWriter(fh, fieldnames=cols)
        if old_cols is None:
            wr.writeheader()
        wr.writerow(row)
    return path


def write_file_summaries(csv_path: str) -> list:
    """Mean and SD per StimCode x JointAngle, beside the trials CSV.

    *_summary.csv           excludes INVALID trials and Overall_Quality FLAG
                            rows: the summary for primary analysis.
    *_summary_allflags.csv  excludes INVALID only, to see whether the flags
                            change the means.

    Both carry N_trials per group and N_valid per metric. Written with the
    trials CSV every time (moved here from the app window, so an update
    refreshes them too rather than leaving the previous version's).
    """
    from .stage2 import _metric_cols_from_df

    df = pd.read_csv(csv_path)
    if df.empty:
        return []
    if 'Trial_Invalid' in df.columns:
        df = df[df['Trial_Invalid'].ne('INVALID')].copy()
    df_clean = (df[df['Overall_Quality'].ne('FLAG')].copy()
                if 'Overall_Quality' in df.columns else df.copy())
    by_cols = [c for c in ['StimCode', 'JointAngle'] if c in df.columns]
    metric_cols = _metric_cols_from_df(df)

    def _summarise(data):
        rows = []
        for keys, grp in data.groupby(by_cols, dropna=False):
            if not isinstance(keys, tuple):
                keys = (keys,)
            out = dict(zip(by_cols, keys))
            out['N_trials'] = len(grp)
            for mc in metric_cols:
                col = pd.to_numeric(grp[mc], errors='coerce').dropna()
                out[f'{mc}_mean'] = round(float(col.mean()), 6) if len(col) else float('nan')
                out[f'{mc}_SD'] = round(float(col.std()), 6) if len(col) > 1 else float('nan')
                out[f'{mc}_N_valid'] = len(col)
            rows.append(out)
        return pd.DataFrame(rows)

    clean_path = csv_path.replace('_trials.csv', '_summary.csv')
    all_path = csv_path.replace('_trials.csv', '_summary_allflags.csv')
    _summarise(df_clean).to_csv(clean_path, index=False)
    _summarise(df).to_csv(all_path, index=False)
    return [clean_path, all_path]


def write_outputs(inspector, derivatives_root: str,
                  sub_label: str = "",
                  save_pngs: bool = True,
                  context: dict | None = None) -> dict:
    """
    Write every output for one recording: the trials CSV, its two summary
    CSVs, the figures (optional), the provenance record, the shared
    definitions file and a line in the export log.

    Outputs land in derivatives/<sub>/<ses>/beh/ and lead with the
    recording's own name, so the folder sorts by recording rather than by
    which tool wrote the file. See naming.py.

    *context* describes how the export was made, for the provenance record:
    mode ('interactive' or 'update'), polarity, marker source, stim codes,
    session facts. See provenance.build_record.
    """
    from . import provenance as P

    out_dir   = naming.output_dir(derivatives_root, sub_label)
    base_name = naming.base_name(inspector.input_file)

    df = build_results_dataframe(inspector)

    csv_file  = os.path.join(out_dir, f"{base_name}_trials.csv")

    df.rename(columns=EXT_UNIT_MAP).to_csv(
        csv_file, index=False, encoding='utf-8-sig')
    summary_files = write_file_summaries(csv_file)

    # One shared definitions file for the whole study, refreshed here rather
    # than copied beside every CSV.
    defs_file = write_definitions(derivatives_root)

    figures_dir = None
    figure_files = []
    if save_pngs:
        figures_dir = os.path.join(out_dir, "figures")
        os.makedirs(figures_dir, exist_ok=True)
        stamp = (f"Twitch Torque Analyser v{P.TOOL_VERSION}  ·  "
                 f"{P.now_iso()[:16].replace('T', ' ')}  ·  {P.analyst_name()}")
        figure_files = write_pngs(inspector, df, figures_dir, base_name, stamp=stamp)

    record = P.build_record(inspector, csv_file,
                            [csv_file] + summary_files + figure_files, context)
    record["outputs"]["figures"] = len(figure_files) if save_pngs else "not written"
    prov_file = P.write_sidecar(csv_file, record)
    # Everything for this recording is written by now. A study-wide log that
    # cannot be updated is reported, not allowed to turn a complete export
    # into "Save error" (which also left the file unmarked in the queue).
    warnings = []
    try:
        log_export(derivatives_root, csv_file, n_trials=len(df), record=record)
    except Exception as exc:
        warnings.append(f"The study's export log ({PROVENANCE_LOG}) could not be "
                        f"updated: {exc}. This recording's outputs are complete; "
                        "its provenance record has the same details.")

    return dict(csv_file=csv_file, defs_file=defs_file,
                figures_dir=figures_dir, summary_files=summary_files,
                provenance_file=prov_file, record=record,
                warnings=warnings)
