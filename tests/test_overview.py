"""The inspector's overview strip says whether a stimulus is on a contraction."""
import numpy as np
import pytest

from tests.test_levels import _recording, FS


@pytest.fixture
def insp(tk_root):
    from twitch_torque.inspector import TwitchInspectorWindow
    sig = _recording(250.0, 70.0)
    w = TwitchInspectorWindow(
        parent=tk_root, sig=sig.copy(), fs=FS, times=[5.0, 12.0, 16.0],
        codes=['A', 'F', 'A'], input_file='x.smr', channel_data={'RawTorque': sig.copy()},
        torque_channel='RawTorque', on_finish=lambda i: None, session_data=None,
        sig_raw=sig.copy(), filter_settings={})
    w.auto_place_enabled = False
    yield w
    w.window.destroy()


def _show(w, i):
    w.idx = i
    w.cur = w.codes[i]
    w._auto_detected.add(i)
    w.view_mvc = False
    w._draw()


def test_overview_names_a_contraction(insp):
    _show(insp, 1)
    assert 'ON A CONTRACTION' in insp.ax_ov.get_title(loc='left')
    assert any('on a contraction' in t.get_text() for t in insp.ax.texts)


def test_overview_names_rest(insp):
    _show(insp, 0)
    assert insp.ax_ov.get_title(loc='left').startswith('Overview') 
    assert 'At rest' in insp.ax_ov.get_title(loc='left')
    assert not any('on a contraction' in t.get_text() for t in insp.ax.texts)


def test_overview_box_follows_the_working_view(insp):
    _show(insp, 0)
    insp.ax.set_xlim(4.9, 5.4)
    x0 = insp._ov_span.get_x()
    assert x0 == pytest.approx(4.9) and insp._ov_span.get_width() == pytest.approx(0.5)


def test_overview_shows_the_whole_contraction(insp):
    _show(insp, 1)
    lo, hi = insp.ax_ov.get_xlim()
    assert lo <= 10.0 and hi >= 14.0           # MVC runs 10-14 s
    assert insp.ax_ov.get_ylim()[1] >= 250.0


@pytest.mark.parametrize('tool', ['zoom', 'pan'])
def test_toolbar_drag_places_no_marker(insp, tool):
    from matplotlib.backend_bases import MouseEvent
    _show(insp, 0)
    insp.onsets.clear(); insp.offsets.clear()
    insp.canvas.draw()
    getattr(insp.toolbar, tool)()
    x, y = insp.ax.transData.transform((5.1, 1.0))
    for name, dx in (('button_press_event', 0), ('button_release_event', 40)):
        insp.canvas.callbacks.process(name, MouseEvent(name, insp.canvas, x + dx, y, button=1))
    getattr(insp.toolbar, tool)()                      # tool off again
    assert insp.onsets == {} and insp.offsets == {}
    # With the tool off, the same click places an onset as before.
    insp.canvas.callbacks.process('button_press_event',
                                  MouseEvent('button_press_event', insp.canvas, x, y, button=1))
    assert insp.onsets.get(0) == pytest.approx(5.1, abs=0.01)
