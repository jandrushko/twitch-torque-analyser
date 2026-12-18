"""
The single filter implementation (filters.py) and its callers.

Run from the package root:  python -m pytest tests -q
"""
import numpy as np
import pytest
from scipy.signal import butter, filtfilt, iirnotch

from twitch_torque import filters as F

FS = 5000.0
RNG = np.random.default_rng(0)
Y = np.cumsum(RNG.normal(0, 1, 20000))


def test_default_is_exactly_a_zero_phase_50hz_butterworth():
    b, a = butter(2, 50 / (FS / 2), btype='low')
    got = F.build_filter_fn(F.DEFAULT_FILTER_SETTINGS, FS)(Y)
    assert np.array_equal(got, filtfilt(b, a, Y))


def test_band_and_notch_are_applied_in_order():
    s = dict(hp=1.0, lp=100.0, bp_ord=3, notch=True, nf=50.0, nq=30.0)
    nyq = FS / 2
    b1, a1 = butter(3, [1 / nyq, 100 / nyq], btype='band')
    b2, a2 = iirnotch(50 / nyq, 30)
    want = filtfilt(b2, a2, filtfilt(b1, a1, Y))
    assert np.array_equal(F.build_filter_fn(s, FS)(Y), want)


def test_nothing_switched_on_gives_no_filter():
    assert F.build_filter_fn({}, FS) is None
    assert F.build_filter_fn(dict(hp=0, lp=0, notch=False), FS) is None


@pytest.mark.parametrize('settings, msg', [
    (dict(hp=60.0, lp=50.0), 'must be below'),           # used to become HP only
    (dict(hp=50.0, lp=50.0), 'must be below'),
    (dict(lp=2500.0), 'Nyquist'),                         # used to be skipped
    (dict(hp=3000.0), 'Nyquist'),
    (dict(lp=50.0, bp_ord=0), 'order'),
    (dict(lp=-5.0), 'negative'),
    (dict(notch=True, nf=2600.0), 'notch'),
    (dict(notch=True, nf=50.0, nq=0.0), 'Q'),
])
def test_impossible_settings_raise_instead_of_changing_the_filter(settings, msg):
    with pytest.raises(F.FilterSettingsError, match=msg):
        F.build_filter_fn(settings, FS)


def test_filter_does_not_modify_its_input():
    y = Y.copy()
    F.build_filter_fn(F.DEFAULT_FILTER_SETTINGS, FS)(y)
    assert np.array_equal(y, Y)


# ── The inspector uses the shared filter ────────────────────────────────────

@pytest.fixture
def inspector(tk_root):
    import matplotlib
    matplotlib.use('TkAgg')
    from twitch_torque.inspector import TwitchInspectorWindow
    t = np.arange(0, 20, 1 / FS)
    sig = np.where((t > 5) & (t < 5.2), 30.0, 0.0) + RNG.normal(0, 1, t.size)
    insp = TwitchInspectorWindow(
        parent=tk_root, sig=sig.copy(), fs=FS, times=[5.0], codes=['F'],
        input_file='x.smr', channel_data={'RawTorque': sig.copy()},
        torque_channel='RawTorque', on_finish=lambda i: None,
        session_data=None, sig_raw=sig.copy(),
        filter_settings=dict(F.DEFAULT_FILTER_SETTINGS))
    yield insp, sig
    insp.window.destroy()


def test_inspector_applies_the_shared_filter(inspector):
    insp, raw = inspector
    want = F.build_filter_fn(F.DEFAULT_FILTER_SETTINGS, FS)(raw)
    assert np.array_equal(insp.sig, want)


def test_inspector_keeps_its_filter_when_given_impossible_settings(inspector, monkeypatch):
    insp, raw = inspector
    before = insp.sig.copy()
    shown = []
    from twitch_torque import inspector as I
    monkeypatch.setattr(I.messagebox, 'showerror', lambda *a, **k: shown.append(a))
    insp._apply_filter_settings(dict(hp=60.0, lp=50.0), redraw=False)
    assert shown, 'the analyst must be told'
    assert np.array_equal(insp.sig, before)
    assert insp.filter_settings == F.DEFAULT_FILTER_SETTINGS
