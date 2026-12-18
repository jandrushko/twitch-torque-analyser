"""
Contraction and noise levels are relative to the recording (levels.py),
so the same rules hold for any muscle size, dynamometer offset and units.
"""
import numpy as np
import pytest

from twitch_torque.levels import SignalLevels

FS = 1000.0


def _recording(mvc, twitch, offset=0.0, noise=0.01, seed=0):
    """Rest, a resting twitch at 5 s, an MVC from 10-14 s with a stimulus at
    12 s, and a resting twitch at 16 s. Amplitudes in any unit."""
    rng = np.random.default_rng(seed)
    t = np.arange(0, 30, 1 / FS)
    sig = np.full(t.size, offset) + rng.normal(0, noise * twitch, t.size)
    for s in (5.0, 16.0, 12.0):
        m = (t >= s) & (t < s + 0.3)
        sig[m] += twitch * np.sin(np.pi * (t[m] - s) / 0.3)
    m = (t >= 10) & (t < 14)
    sig[m] += mvc
    return sig


@pytest.mark.parametrize('mvc, twitch, offset', [
    (250.0, 70.0, 0.0),      # quadriceps, Nm
    (10.0, 1.5, 0.0),        # hand muscle, Nm: never above 20 Nm
    (250.0, 70.0, 30.0),     # limb weight on the dynamometer at rest
    (250.0, 70.0, -40.0),
    (2.0, 0.5, 1.2),         # in volts
])
def test_contraction_is_found_at_any_scale_and_offset(mvc, twitch, offset):
    L = SignalLevels(_recording(mvc, twitch, offset), FS)
    assert L.on_contraction(int(12.0 * FS))
    assert not L.on_contraction(int(5.0 * FS))
    assert not L.on_contraction(int(16.0 * FS))


def test_levels_scale_with_the_signal():
    a = SignalLevels(_recording(250.0, 70.0), FS)
    b = SignalLevels(_recording(250.0, 70.0) * 0.04 + 3.0, FS)   # same shape, other units
    i = int(12.0 * FS)
    assert b.above_rest(i) / b.range(i) == pytest.approx(a.above_rest(i) / a.range(i), rel=1e-6)
    assert b.noise_floor(i) == pytest.approx(a.noise_floor(i) * 0.04, rel=1e-6)


def test_rest_follows_a_slow_drift():
    sig = _recording(250.0, 70.0) + np.linspace(0, 60, int(30 * FS))   # 60 Nm drift
    L = SignalLevels(sig, FS)
    assert not L.on_contraction(int(16.0 * FS))
    assert L.on_contraction(int(12.0 * FS))
