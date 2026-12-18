"""Wheel zoom and keyboard nudging in the inspector."""
import pytest
from matplotlib.backend_bases import MouseEvent

from tests.test_overview import insp, _show   # noqa: F401  (fixture)
from tests.test_levels import FS


def _scroll(w, x, button, key=None):
    px, py = w.ax.transData.transform((x, sum(w.ax.get_ylim()) / 2))
    ev = MouseEvent('scroll_event', w.canvas, px, py, button=button, key=key, step=1)
    w.canvas.callbacks.process('scroll_event', ev)


def test_wheel_zooms_time_about_the_pointer(insp):
    _show(insp, 0)
    lo, hi = insp.ax.get_xlim()
    _scroll(insp, 5.1, 'up')
    lo2, hi2 = insp.ax.get_xlim()
    assert (hi2 - lo2) == pytest.approx(0.8 * (hi - lo))
    # The point under the pointer stays where it was.
    assert (5.1 - lo2) / (hi2 - lo2) == pytest.approx((5.1 - lo) / (hi - lo))
    _scroll(insp, 5.1, 'down')
    assert insp.ax.get_xlim() == pytest.approx((lo, hi))


def test_shift_wheel_zooms_torque_only(insp):
    _show(insp, 0)
    xl, yl = insp.ax.get_xlim(), insp.ax.get_ylim()
    _scroll(insp, 5.1, 'up', key='shift')
    assert insp.ax.get_xlim() == pytest.approx(xl)
    assert (insp.ax.get_ylim()[1] - insp.ax.get_ylim()[0]) == pytest.approx(0.8 * (yl[1] - yl[0]))


def test_nudge_moves_the_active_marker_one_sample_and_keeps_the_zoom(insp):
    _show(insp, 0)
    insp.onsets[0], insp.offsets[0] = 5.020, 5.300
    insp._confirm(0, 'onsets')
    insp._draw(preserve=True)
    insp.ax.set_xlim(5.0, 5.1)
    insp.nudge(+1)
    assert insp.onsets[0] == pytest.approx(5.020 + 1 / FS)
    insp.nudge(-10)
    assert insp.onsets[0] == pytest.approx(5.020 - 9 / FS)
    assert insp.ax.get_xlim() == pytest.approx((5.0, 5.1))      # zoom kept
    assert insp.offsets[0] == 5.300                              # other untouched


def test_tab_swaps_and_order_is_kept(insp):
    _show(insp, 0)
    insp.onsets[0], insp.offsets[0] = 5.020, 5.022
    insp._confirm(0, 'offsets')
    insp.swap_active_mark()
    assert insp.active_mark() == 'onsets'
    insp.nudge(+1)
    insp.nudge(+1)                    # would reach the offset: refused
    assert insp.onsets[0] == pytest.approx(5.021)
    # The active marker is drawn thicker than the other.
    lines = insp._marker_lines()
    assert lines['onsets'].get_linewidth() > lines['offsets'].get_linewidth()


def test_mvc_view_keeps_its_own_zoom(insp):
    _show(insp, 1)
    insp.view_mvc = True
    insp.mvc_onsets[1], insp.mvc_offsets[1] = 10.2, 13.8
    insp._draw()
    insp.ax.set_xlim(10.0, 10.5)
    insp._confirm(1, 'mvc_onsets')
    insp.nudge(+5)
    assert insp.mvc_onsets[1] == pytest.approx(10.205)
    assert insp.ax.get_xlim() == pytest.approx((10.0, 10.5))
    # Back in the twitch view the MVC zoom does not follow.
    insp.view_mvc = False
    insp._draw(preserve=True)
    assert insp.ax.get_xlim() != pytest.approx((10.0, 10.5))
