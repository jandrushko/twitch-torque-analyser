"""
Channels recorded at different rates and start times.

A .smr can hold torque at one rate and position or EMG at another, each
with its own start time. Everything must use the channel's own values.
"""
import numpy as np
import pytest

from twitch_torque import filters as F
from twitch_torque.spike2_smr import ChannelData

FS_T, FS_X = 2000.0, 100.0


def _data():
    t = np.arange(0, 20, 1 / FS_T)
    torque = np.where((t > 5.003) & (t < 5.2), 30.0, 0.0)
    pos = np.full(int(20 * FS_X), 1.5)
    pos[int(10 * FS_X):] = 3.0
    cd = ChannelData(RawTorque=torque, Position=pos, Torque2=-torque[::2].copy())
    cd.fs.update(RawTorque=FS_T, Position=FS_X, Torque2=FS_T / 2)
    cd.t_start.update(RawTorque=0.0001, Position=0.004, Torque2=0.0)
    return cd


def test_channeldata_rate_and_start():
    cd = _data()
    assert cd.rate('Position') == FS_X and cd.start('Position') == 0.004
    assert cd.copy().rate('Torque2') == FS_T / 2


@pytest.fixture
def insp(tk_root, monkeypatch):
    import matplotlib
    matplotlib.use('TkAgg')
    from twitch_torque.inspector import TwitchInspectorWindow
    from twitch_torque import flip_polarity_v2
    monkeypatch.setattr(flip_polarity_v2, 'auto_flip_if_needed',
                        lambda arr, fs, parent=None: (-arr, True))
    cd = _data()
    w = TwitchInspectorWindow(
        parent=tk_root, sig=cd['RawTorque'].copy(), fs=FS_T, times=[5.0, 12.0],
        codes=['A', 'A'], input_file='x.smr', channel_data=cd,
        torque_channel='RawTorque', on_finish=lambda i: None, session_data=None,
        sig_raw=cd['RawTorque'].copy(), filter_settings=dict(F.DEFAULT_FILTER_SETTINGS))
    yield w
    w.window.destroy()


def test_stim_is_drawn_on_the_torque_clock(insp):
    assert insp.stim_on_signal_clock(0) == pytest.approx(5.0 - 0.0001)


def test_extra_channel_uses_its_own_rate_and_start(insp):
    insp.emg_var.set('Position')
    insp._draw()
    line = insp.ax_emg.get_lines()[0]
    x, y = line.get_xdata(), line.get_ydata()
    assert np.diff(x)[0] == pytest.approx(1 / FS_X)
    # Sample k of Position sits at 0.004 + k/100 on the event clock, so at
    # 0.0039 + k/100 on the torque clock.
    k = int(round((x[0] - 0.0039) * FS_X))
    assert x[0] == pytest.approx(0.0039 + k / FS_X)
    assert set(np.unique(y)) <= {1.5, 3.0}


def test_switching_torque_channel_rebuilds_rate_polarity_and_filter(insp):
    insp.auto_place_enabled = False
    insp.onsets[0] = 5.01
    import twitch_torque.inspector as I
    I.messagebox.askyesno = lambda *a, **k: True
    insp.torque_ch_var.set('Torque2')
    insp._switch_torque_channel()
    assert insp.torque_channel == 'Torque2'
    assert insp.fs == FS_T / 2
    assert insp.flipped is True
    want = F.build_filter_fn(F.DEFAULT_FILTER_SETTINGS, FS_T / 2)(-_data()['Torque2'])
    assert np.array_equal(insp.sig, want)
    assert insp.onsets == {}
    # The old channel is back to what was recorded.
    assert np.array_equal(insp.channel_data['RawTorque'], _data()['RawTorque'])


def test_pngs_are_written_without_pyplot(insp, tmp_path):
    import matplotlib.pyplot as plt
    from twitch_torque.exporter_va_v2 import build_results_dataframe
    from twitch_torque.figures import write_pngs
    insp.onsets[0], insp.offsets[0] = 5.004, 5.25
    insp.mvc_onsets[1], insp.mvc_offsets[1] = 10.5, 13.0
    insp.onsets[1], insp.offsets[1] = 12.004, 12.2
    write_pngs(insp, build_results_dataframe(insp), str(tmp_path), 'rec')
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ['rec_trial_001_twitch.png', 'rec_trial_002_MVC.png',
                     'rec_trial_002_twitch.png']
    assert all(p.stat().st_size > 10_000 for p in tmp_path.iterdir())
    assert plt.get_fignums() == []
