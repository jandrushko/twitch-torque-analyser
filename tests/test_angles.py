"""Joint angle from a position channel (angles.py, inspector_angles.py)."""
import numpy as np
import pytest

from twitch_torque import angles as A
from twitch_torque.spike2_smr import ChannelData


def test_finds_a_position_channel_by_name():
    assert A.find_position_channel(['EMG 1', 'RawTorque', 'Position']) == 'Position'
    assert A.find_position_channel(['Knee angle', 'Torque']) == 'Knee angle'
    assert A.find_position_channel(['EMG 1', 'RawTorque']) is None
    assert A.find_position_channel(['Position'], exclude=('Position',)) is None


def test_position_read_at_its_own_rate_and_start():
    fs, t0 = 100.0, 0.004
    pos = np.r_[np.full(1000, 1.5), np.full(1000, 15.0)]      # 10 s each
    val, jit = A.positions_at(pos, fs, t0, [5.0, 15.0, 10.3, 0.1])
    assert val[0] == 1.5 and val[1] == 15.0
    assert jit[2] > 10                         # moving across the window
    assert np.isnan(val[3])                    # window before the recording


def test_groups_split_on_the_gap_and_keep_outliers_apart():
    v = [1.4, 1.5, 1.6, -12.1, -12.4, -6.6, 1.5, -12.2]
    g = A.group_positions(v, jitter=[0.05] * len(v))
    assert [x['members'] for x in g] == [[3, 4, 7], [5], [0, 1, 2, 6]]
    assert g[1]['center'] == -6.6


def test_one_position_is_one_group():
    v = 3.0 + np.random.default_rng(0).normal(0, 0.05, 20)
    assert len(A.group_positions(v, np.full(20, 0.05))) == 1


def test_suggestions_and_disagreements():
    g = A.group_positions([1.5, 1.5, 15.0, 15.0, 15.0], [0.0] * 5)
    labels = {0: '80deg', 1: '80deg', 2: '30deg', 3: '30deg', 4: '80deg'}
    assert A.suggest_labels(g, labels) == ['80deg', '30deg']
    assert A.disagreements(g, labels) == [(4, '80deg', '30deg')]
    # Untouched trials (the default label) suggest nothing.
    assert A.suggest_labels(g, {i: '80deg' for i in range(5)}, default='80deg') == [None, None]
    # Once anything is labelled, the default is a real label.
    assert A.suggest_labels(g, labels, default='80deg') == ['80deg', '30deg']


# ── Inspector ────────────────────────────────────────────────────────────────

FS = 1000.0


@pytest.fixture
def insp(tk_root, monkeypatch):
    from twitch_torque import inspector as I
    from twitch_torque.inspector_angles import AnglesMixin
    monkeypatch.setattr(AnglesMixin, '_position_memory', [])
    t = np.arange(0, 60, 1 / FS)
    tq = np.zeros(t.size)
    pos = np.where(t < 30, 1.5, 15.0)
    pos[(t > 39) & (t < 41)] = 8.0                 # one stimulus mid-move
    cd = ChannelData(RawTorque=tq, Position=pos[::10].copy())
    cd.fs.update(RawTorque=FS, Position=FS / 10)
    cd.t_start.update(RawTorque=0.0, Position=0.0)
    opened = []
    monkeypatch.setattr(I.TwitchInspectorWindow, 'open_angle_dialog',
                        lambda self, *a: opened.append(True))
    w = I.TwitchInspectorWindow(
        parent=tk_root, sig=tq.copy(), fs=FS, times=[5.0, 10.0, 35.0, 40.0, 50.0],
        codes=['A'] * 5, input_file='x.smr', channel_data=cd, torque_channel='RawTorque',
        on_finish=lambda i: None, session_data=None, sig_raw=tq.copy(), filter_settings={})
    w.window.update()
    yield w, opened
    w.window.destroy()


def test_new_file_is_grouped_and_asks_for_names(insp):
    w, opened = insp
    assert w.angle_channel == 'Position'
    assert [g['members'] for g in w.position_groups] == [[0, 1], [3], [2, 4]]
    assert w.angles_need_review()
    w.window.after(500, lambda: None)
    w.window.update()
    import time; t_end = time.time() + 1
    while time.time() < t_end:
        w.window.update()
    assert opened


def test_dialog_labels_whole_groups_and_exports_position(insp, monkeypatch):
    from twitch_torque.inspector import TwitchInspectorWindow as W
    from twitch_torque.inspector_angles import AnglesMixin
    from twitch_torque.exporter_va_v2 import build_results_dataframe
    w, _ = insp
    dlg = AnglesMixin.open_angle_dialog(w, '80deg', ['80deg', '30deg'])
    combos = [c for c in dlg.winfo_children() if c.winfo_class() == 'TCombobox']
    for c, name in zip(combos, ['80deg', 'moving', '30deg']):
        c.set(name)
    [b for b in dlg.winfo_children() if b.winfo_class() == 'Frame'][0] \
        .winfo_children()[0].invoke()
    assert w.joint_angles == {0: '80deg', 1: '80deg', 2: '30deg', 3: 'moving', 4: '30deg'}
    assert not w.angles_need_review()
    df = build_results_dataframe(w)
    assert list(df['JointPosition'].round(2)) == [1.5, 1.5, 15.0, 8.0, 15.0]
    assert w.to_session_dict()['angle_channel'] == 'Position'
