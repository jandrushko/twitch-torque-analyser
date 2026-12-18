"""
Synthetic verification of twitch_torque.exporter_va_v2.

Builds a fake torque signal with known SIT and RTT amplitudes so the
expected VA is known analytically, then checks the exporter against it.

Run:  python test_exporter_va_v2.py
"""
import numpy as np
import pandas as pd

from twitch_torque.metrics import calc_metrics

FS  = 1000.0
DUR = 62.0
N   = int(FS * DUR)
sig = np.zeros(N)


def _tw(amp, tau=0.05):
    tt = np.arange(0, int(0.6 * FS)) / FS
    return amp * (tt / tau) * np.exp(1 - tt / tau)


def add_twitch(stim_t, amp, delay=0.02):
    i0 = int((stim_t + delay) * FS)
    w = _tw(amp)
    sig[i0:i0 + len(w)] += w


def add_plateau(t0, t1, level, ramp=0.5):
    i0, i1, r = int(t0 * FS), int(t1 * FS), int(ramp * FS)
    sig[i0:i0 + r]      += np.linspace(0, level, r)
    sig[i0 + r:i1 - r]  += level
    sig[i1 - r:i1]      += np.linspace(level, 0, r)


def add_stepped_mvc():
    """
    Submaximal hold at 80 Nm, stimulus delivered there, THEN the
    participant pushes on to 100 Nm. Tests the plateau correction.
        20.0-20.5 ramp 0 -> 80
        20.5-24.0 hold 80          (stim at 22.0)
        24.0-24.5 ramp 80 -> 100
        24.5-26.5 hold 100
        26.5-27.0 ramp 100 -> 0
    """
    def seg(a, b, x, y):
        i, j = int(a * FS), int(b * FS)
        sig[i:j] += np.linspace(x, y, j - i)
    seg(20.0, 20.5, 0, 80)
    seg(20.5, 24.0, 80, 80)
    seg(24.0, 24.5, 80, 100)
    seg(24.5, 26.5, 100, 100)
    seg(26.5, 27.0, 100, 0)


# ── Protocol ─────────────────────────────────────────────────────────────────
# Control twitches are delivered 5 s after MVC OFFSET, matching the protocol.
#
# idx  description                              expected VA
#  0   MVC A, plateau 100, SIT 5                80.0   (corr 80.0)
#  1   resting twitch, RTT 25
#  2   MVC B, stim on 80 Nm hold, SIT 2         92.0   (corr 93.6)
#  3   resting twitch, RTT 25
#  4   MVC C, plateau 100, SIT 30              -20.0   -> out of range
#  5   resting twitch, RTT 25
#  6   MVC D, SIT 4   -> next stim is MVC E      NaN   -> pairing refused
#  7   MVC E, SIT 4   -> control is INVALID      NaN   -> pairing refused
#  8   resting twitch, flagged INVALID

add_plateau(5.0, 12.0, 100);  add_twitch(8.5, 5.0)
add_twitch(17.0, 25.0)                       # 12.0 + 5 s
add_stepped_mvc();            add_twitch(22.0, 2.0)
add_twitch(32.0, 25.0)                       # 27.0 + 5 s
add_plateau(35.0, 38.0, 100); add_twitch(36.5, 30.0)
add_twitch(43.0, 25.0)                       # 38.0 + 5 s
add_plateau(46.0, 49.0, 100); add_twitch(47.5, 4.0)
add_plateau(50.0, 53.0, 100); add_twitch(51.5, 4.0)
add_twitch(58.0, 25.0)                       # 53.0 + 5 s, but INVALID

stim_times = [8.5, 17.0, 22.0, 32.0, 36.5, 43.0, 47.5, 51.5, 58.0]
mvc_bounds = {0: (5.0, 12.0), 2: (20.0, 27.0), 4: (35.0, 38.0),
              6: (46.0, 49.0), 7: (50.0, 53.0)}
EXPECTED = {0: 80.0, 2: 92.0, 4: -20.0}
EXPECTED_CORR = {0: 80.0, 2: 93.6, 4: -20.0}
EXPECTED_GAP = 5.0


class FakeInspector:
    """Minimal stand-in exposing only what the exporters read."""
    def __init__(self):
        self.sig   = sig
        self.fs    = FS
        self.times = np.array(stim_times)
        self.codes = np.array(['S'] * len(stim_times))
        self.input_file = 'synthetic.smr'
        self.onsets  = {i: s + 0.02 for i, s in enumerate(stim_times)}
        self.offsets = {i: s + 0.50 for i, s in enumerate(stim_times)}
        self.mvc_onsets  = {i: v[0] for i, v in mvc_bounds.items()}
        self.mvc_offsets = {i: v[1] for i, v in mvc_bounds.items()}
        self.joint_angles   = {i: '80deg' for i in range(len(stim_times))}
        self.invalid_trials = {8}     # control twitch for MVC E is rejected
        self.metrics = {
            i: calc_metrics(self.sig, self.fs, self.onsets[i],
                            self.offsets[i], self.times[i],
                            is_superimposed=(i in self.mvc_onsets))
            for i in range(len(stim_times))
        }


insp = FakeInspector()

print('=== recovered twitch peaks ===')
for i in range(len(stim_times)):
    kind = 'SIT' if i in mvc_bounds else 'RTT'
    print(f'  trial {i+1}  {kind}  Peak = {insp.metrics[i]["Peak"]:7.3f} Nm')


pd.set_option('display.width', 220)
pd.set_option('display.max_columns', 30)

from twitch_torque import exporter_va_v2 as new_exp

df_new = new_exp.build_results_dataframe(insp)

print('\n=== exporter_va_v2.py ===')
print(df_new[['Index', 'Trial_Invalid', 'VA_percent', 'VA_percent_corrected',
              'VA_Control_Index', 'VA_Control_Gap', 'VA_Gap_Reference',
              'Plateau_Ratio', 'T_at_Stim', 'VA_Warning']]
      .round(3).to_string(index=False))

# ── Assertions ───────────────────────────────────────────────────────────────
fails = []
for i, exp in EXPECTED.items():
    got = df_new.loc[i, 'VA_percent']
    if not np.isclose(got, exp, atol=0.05):
        fails.append(f'trial {i+1}: VA {got} != expected {exp}')
for i, exp in EXPECTED_CORR.items():
    got = df_new.loc[i, 'VA_percent_corrected']
    # atol 0.1: the decaying tail of the synthetic twitch leaks past the
    # marked twitch offset into the PostMVCPeak window (which runs from
    # twitch offset to MVC offset), inflating PostMVCPeak by ~0.05 Nm and
    # shifting the correction factor very slightly. Artefact of the
    # synthetic waveform, not of the VA code, but it does show that
    # PostMVCPeak is sensitive to where the twitch offset is placed.
    if not np.isclose(got, exp, atol=0.1):
        fails.append(f'trial {i+1}: corrected VA {got} != expected {exp}')
for i in (6, 7):
    if not np.isnan(df_new.loc[i, 'VA_percent']):
        fails.append(f'trial {i+1}: VA should have been refused')
if not df_new.loc[4, 'VA_Warning']:
    fails.append('trial 5: out-of-range VA was not flagged')
for i in EXPECTED:
    got = df_new.loc[i, 'VA_Control_Gap']
    if not np.isclose(got, EXPECTED_GAP, atol=0.01):
        fails.append(f'trial {i+1}: gap {got} != expected {EXPECTED_GAP}')
    if df_new.loc[i, 'VA_Gap_Reference'] != 'MVC offset':
        fails.append(f'trial {i+1}: gap not measured from MVC offset')

# ── Plateau threshold ────────────────────────────────────────────────────────
# Trial 3 holds 80 Nm then pushes to 100, so the stimulus lands at 100% of
# the PRE-stim peak: Plateau_Ratio is about 1.0 and must NOT warn, even
# though the corrected VA differs from the uncorrected one (which uses
# PostMVCPeak). This is the case the old my-denominator-included-the-twitch
# estimate got wrong.
if abs(float(df_new.loc[2, 'Plateau_Ratio']) - 1.0) > 0.02:
    fails.append(f'trial 3 plateau ratio should be ~1.0, '
                 f'got {df_new.loc[2, "Plateau_Ratio"]}')
if df_new.loc[2, 'Plateau_Warning']:
    fails.append('trial 3 should not carry a plateau warning')

from twitch_torque.exporter_va_v2 import PLATEAU_MIN_RATIO
if PLATEAU_MIN_RATIO != 0.80:
    fails.append(f'PLATEAU_MIN_RATIO should be 0.80, got {PLATEAU_MIN_RATIO}')

# The warning must fire below the threshold and not above it.
from twitch_torque.exporter_va_v2 import _plateau_ratio as _pr
_fs = 1000.0
for held, should_warn in ((1.00, False), (0.85, False), (0.75, True)):
    s = np.zeros(int(6 * _fs))
    s[int(1 * _fs):int(3 * _fs)] = 100.0          # rise to a 100 Nm peak
    s[int(3 * _fs):int(5 * _fs)] = 100.0 * held   # then settle at `held`
    ratio, warn = _pr(s, _fs, {0: 1.0}, [4.0], 0)
    if (bool(warn) != should_warn):
        fails.append(f'held {held:.2f} (ratio {ratio:.2f}): '
                     f'warn={bool(warn)}, expected {should_warn}')

print('\n=== RESULT ===')
print('ALL CHECKS PASSED' if not fails else 'FAILURES:\n  ' + '\n  '.join(fails))

if fails and __name__ == '__main__':
    raise SystemExit(1)
