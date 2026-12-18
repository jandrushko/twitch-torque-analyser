"""
Exact-value tests for the step-1 audit fixes (A1-A4, B1, C1, D1).

Run from the package root:  python -m pytest tests -q
"""
import math

import numpy as np
import pandas as pd
import pytest

from twitch_torque import metrics as M
from twitch_torque import exporter_va_v2 as E
from twitch_torque import settings as S
from twitch_torque import stage2
from twitch_torque.spike2_smr import ChannelData


FS = 5000.0


def _ramp_twitch(rise_ms=60, fall_ms=200, amp=30.0, pre_s=1.0, post_s=1.0):
    """Linear rise to *amp* over rise_ms, linear fall over fall_ms.

    Torque at any time is known exactly, so RFD values can be checked
    to the last digit."""
    n_pre = int(pre_s * FS)
    n_rise = int(rise_ms / 1000 * FS)
    n_fall = int(fall_ms / 1000 * FS)
    n_post = int(post_s * FS)
    rise = np.arange(n_rise + 1) * (amp / n_rise)
    fall = amp - np.arange(1, n_fall + 1) * (amp / n_fall)
    sig = np.concatenate([np.zeros(n_pre), rise, fall, np.zeros(n_post)])
    onset_t = n_pre / FS
    return sig, onset_t


# ── A1: RFD windows end at onset + X and are blank past the peak ───────────

def test_rfd_windows_inside_rise_are_exact():
    sig, on = _ramp_twitch(rise_ms=60, amp=30.0)
    m = M.calc_metrics(sig, FS, on, on + 0.5, on - 0.02)
    slope = 30.0 / 0.060                                    # 500 Nm/s
    assert m['RFD_0_50ms'] == pytest.approx(slope, rel=1e-12)
    for w in (100, 150, 200):
        assert math.isnan(m[f'RFD_0_{w}ms']), w             # past the 60 ms peak


def test_rfd_segment_blank_when_it_crosses_the_peak():
    sig, on = _ramp_twitch(rise_ms=120, amp=30.0)
    m = M.calc_metrics(sig, FS, on, on + 0.5, on - 0.02)
    slope = 30.0 / 0.120                                    # 250 Nm/s
    assert m['RFD_0_50ms'] == pytest.approx(slope, rel=1e-12)
    assert m['RFD_0_100ms'] == pytest.approx(slope, rel=1e-12)
    assert m['RFD_50_100ms'] == pytest.approx(slope, rel=1e-12)
    assert math.isnan(m['RFD_0_150ms'])
    assert math.isnan(m['RFD_100_150ms'])


def test_rfd_old_bug_is_gone():
    """Before the fix every window was clipped at the peak, so 100/150/200
    were all the same number."""
    sig, on = _ramp_twitch(rise_ms=60)
    m = M.calc_metrics(sig, FS, on, on + 0.5, on - 0.02)
    assert not (m['RFD_0_100ms'] == m['RFD_0_150ms'] == m['RFD_0_200ms'])


# ── C1: EMD on the stimulus clock ──────────────────────────────────────────

def test_emd_uses_channel_start_offset():
    sig, on = _ramp_twitch()
    stim = on - 0.020
    m0 = M.calc_metrics(sig, FS, on, on + 0.5, stim)
    m1 = M.calc_metrics(sig, FS, on, on + 0.5, stim, chan_t0=0.0001)
    assert m0['EMD'] == pytest.approx(0.020, abs=1e-12)
    assert m1['EMD'] == pytest.approx(0.0201, abs=1e-12)
    # Nothing but EMD depends on the offset.
    for k in m0:
        if k != 'EMD':
            assert (m0[k] == m1[k]) or (np.isnan(m0[k]) and np.isnan(m1[k])), k


def test_channel_data_copy_keeps_metadata_and_is_independent():
    cd = ChannelData(a=np.zeros(3))
    cd.fs['a'] = 5000.0
    cd.t_start['a'] = 0.0001
    c2 = cd.copy()
    c2['a'] = np.ones(3)
    assert c2.fs == {'a': 5000.0} and c2.t_start == {'a': 0.0001}
    assert cd['a'].sum() == 0.0                              # original untouched


# ── D1: pre-twitch slope ───────────────────────────────────────────────────

def test_pre_twitch_slope_exact():
    t = np.arange(0, 2, 1 / FS)
    sig = 100.0 + 40.0 * t                                   # 40 Nm/s ramp
    assert E.pre_twitch_slope(sig, FS, 1.0) == pytest.approx(40.0, rel=1e-9)
    assert math.isnan(E.pre_twitch_slope(sig, FS, 0.01))     # not enough data


def test_pre_twitch_slope_ignores_plateau_wobble():
    """A flat plateau with a 3 Hz, 3.7 Nm wobble (as seen in the development data).
    A 50 ms fit reads the wobble as a steep ramp; the 400 ms fit must not,
    at any phase and for wobble from 2 to 8 Hz."""
    t = np.arange(0, 3, 1 / FS)
    sig = 300.0 + 3.7 * np.sin(2 * np.pi * 3.0 * t)
    on = 2.025                    # 50 ms window centred on the wobble's steepest rise (t = 2.0)
    n = int(0.05 * FS); i0 = int(on * FS)
    short = np.polyfit(np.arange(n) / FS, sig[i0 - n:i0], 1)[0]
    WOBBLE_FLOOR = 25.0           # Nm/s: the noise floor the VA-point limit is set above
    assert abs(short) > 40.0                                 # a 50 ms fit reads a steep ramp
    assert abs(E.pre_twitch_slope(sig, FS, on, mvc_onset_t=0.5)) < WOBBLE_FLOOR
    for f in (2.0, 3.0, 5.0, 8.0):
        w = 300.0 + 3.7 * np.sin(2 * np.pi * f * t)
        for ph in np.linspace(0, 1, 16, endpoint=False):
            assert abs(E.pre_twitch_slope(w, FS, 2.0 + ph / f, mvc_onset_t=0.5)) < WOBBLE_FLOOR


def test_pre_twitch_slope_skips_the_mvc_rise():
    t = np.arange(0, 3, 1 / FS)
    sig = np.where(t < 0.5, 0.0, 300.0)
    # MVC onset 0.5 s: plateau usable from 0.8 s. Twitch at 0.9 s leaves 100 ms.
    assert math.isnan(E.pre_twitch_slope(sig, FS, 0.9, mvc_onset_t=0.5))
    # Twitch at 1.05 s leaves 250 ms (>= 200): fitted on the plateau only.
    assert E.pre_twitch_slope(sig, FS, 1.05, mvc_onset_t=0.5) == pytest.approx(0.0, abs=1e-9)


# ── Helpers: a headless inspector with one MVC and one control twitch ──────

class _Replay:
    def __init__(self, sig, times, mvc_ramp=0.0):
        self.sig, self.fs = sig, FS
        self.times = np.asarray(times, dtype=float)
        self.codes = ['F'] * len(times)
        self.input_file = 'sub-01_ses-01_test.smr'
        self.onsets, self.offsets, self.metrics = {}, {}, {}
        self.mvc_onsets, self.mvc_offsets = {}, {}
        self.joint_angles = {i: '80deg' for i in range(len(times))}
        self.invalid_trials = set()
        self.filter_settings = {}
        self.chan_t0 = 0.0


def _session(mvc_peaks=(200.0,), ramp=0.0):
    """MVC(s) at 2 s, 12 s, ...; each followed 5 s later by a resting twitch."""
    total = 12.0 * len(mvc_peaks) + 4.0
    t = np.arange(0, total, 1 / FS)
    sig = np.zeros_like(t)
    times = []
    for k, peak in enumerate(mvc_peaks):
        base = 12.0 * k
        mvc = (t >= base + 0.5) & (t < base + 3.0)
        sig[mvc] = peak + ramp * (t[mvc] - (base + 2.0))
        tw = (t >= base + 2.002) & (t < base + 2.062)
        sig[tw] += 20.0
        rt = (t >= base + 7.002) & (t < base + 7.062)
        sig[rt] += 40.0
        times += [base + 2.0, base + 7.0]
    r = _Replay(sig, times)
    for k in range(len(mvc_peaks)):
        i_mvc, i_rest = 2 * k, 2 * k + 1
        base = 12.0 * k
        r.mvc_onsets[i_mvc], r.mvc_offsets[i_mvc] = base + 0.5, base + 3.0
        r.onsets[i_mvc], r.offsets[i_mvc] = base + 2.002, base + 2.06
        r.onsets[i_rest], r.offsets[i_rest] = base + 7.002, base + 7.06
    for i in r.onsets:
        r.metrics[i] = M.calc_metrics(r.sig, FS, r.onsets[i], r.offsets[i],
                                      r.times[i],
                                      is_superimposed=i in r.mvc_onsets)
    return r


# ── A3: the submaximal threshold the Settings dialog changes is the one used

def test_submaximal_threshold_setting_reaches_exporter():
    r = _session(mvc_peaks=(200.0, 170.0))                   # second is 85%
    try:
        S.set_value('submaximal_threshold', 90.0)
        q90 = E.build_results_dataframe(r).loc[2, 'MVC_Submaximal_Flag']
        S.set_value('submaximal_threshold', 80.0)
        q80 = E.build_results_dataframe(r).loc[2, 'MVC_Submaximal_Flag']
    finally:
        S.set_value('submaximal_threshold', 90.0)
    assert q90 == 'FLAG'
    assert q80 in ('', 'OK')


# ── D1 in the table: slope column and VA_Warning note ───────────────────────

def test_ramp_note_and_column():
    flat = E.build_results_dataframe(_session(ramp=0.0))
    steep = E.build_results_dataframe(_session(ramp=200.0))
    assert flat.loc[0, 'PreTwitch_Slope'] == pytest.approx(0.0, abs=1e-6)
    assert steep.loc[0, 'PreTwitch_Slope'] == pytest.approx(200.0, rel=1e-6)
    assert 'MVC moving' not in str(flat.loc[0, 'VA_Warning'])
    assert 'MVC moving at 200 Nm/s' in str(steep.loc[0, 'VA_Warning'])
    # VA error = -slope x (PeakTime - Onset + 25 ms) / RTT x 100
    m, rtt = steep.loc[0], steep.loc[1, 'Peak']
    want = -200.0 * (m['PeakTime'] - m['Onset'] + 0.025) / rtt * 100
    assert m['PreTwitch_VA_Error'] == pytest.approx(want, rel=1e-9)
    assert flat.loc[0, 'PreTwitch_VA_Error'] == pytest.approx(0.0, abs=1e-6)
    assert 'too soon' not in str(flat.loc[0, 'VA_Warning'])
    assert flat.loc[0, 'Overall_Quality'] == steep.loc[0, 'Overall_Quality']
    assert math.isnan(flat.loc[1, 'PreTwitch_Slope'])        # resting twitch


# ── A2: Stage 2 keeps resting and superimposed twitches apart ──────────────

def test_trial_type_splits_same_code():
    df = pd.DataFrame({'MVC_Onset (s)': [1.0, np.nan, 3.0, np.nan]})
    assert list(stage2.trial_type(df)) == [
        'superimposed', 'resting', 'superimposed', 'resting']
    assert {'VA_Control_Index', 'VA_Control_Gap (s)'} <= stage2._NON_METRIC_COLS


# ── A4: study-wide statistics pool per-trial values ─────────────────────────

def test_results_summary_pools_trials(tmp_path):
    """Two trials, VA 60 and 90, plateau 0.70 and 1.00. Before the fix the
    pooled figures were built from the file mean repeated n times, which
    reported VA 75-75, plateau 0.85-0.85 and 0 trials below 0.80."""
    from twitch_torque import results_summary as RS
    from twitch_torque import naming
    d = tmp_path / 'sub-01'
    d.mkdir()
    name = naming.trials_csv('sub-01_ses-01_test.smr')
    pd.DataFrame({
        'Index': [1, 2], 'StimCode': ['F', 'F'],
        'VA_percent (%)': [60.0, 90.0],
        'Plateau_Ratio (0-1)': [0.70, 1.00],
        'Overall_Quality': ['OK', 'OK'],
    }).to_csv(d / name, index=False)
    out = RS.scan(str(tmp_path), E.EXT_COLUMN_ORDER, plateau_threshold=0.80)
    assert out['n_files'] == 1
    assert (out['va']['lo'], out['va']['hi'], out['va']['mean']) == (60.0, 90.0, 75.0)
    assert (out['plateau']['lo'], out['plateau']['hi']) == (0.70, 1.00)
    assert out['n_below_threshold'] == 1
