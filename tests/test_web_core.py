"""The Tk-free core the browser edition runs (inspector_model, workflow,
group, overlay_record), and that it matches the desktop inspector."""
import json
import os
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from tests.test_levels import _recording, FS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIMES, CODES = [5.0, 12.0, 16.0], ['A', 'F', 'A']


def _model(**kw):
    from twitch_torque.inspector_model import InspectorModel
    sig = _recording(250.0, 70.0)
    return InspectorModel(sig.copy(), FS, TIMES, CODES, input_file='x.smr',
                          channel_data={'RawTorque': sig.copy()},
                          torque_channel='RawTorque', sig_raw=sig.copy(), **kw)


# ── Runs without Tk ───────────────────────────────────────────────────────────

NO_TK_SCRIPT = r'''
import sys, os, json, tempfile
for m in ("tkinter", "_tkinter"):
    sys.modules[m] = None                    # Pyodide has no Tk
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, os.path.join(sys.argv[1], "tests"))
import numpy as np
from test_levels import _recording, FS
from twitch_torque import (inspector_model, workflow, group, overlay_record,
                           exporter_va_v2, reprocess_runner, provenance, io,
                           dataset_session, settings, results_summary, angles)
sig = _recording(250.0, 70.0)
m = inspector_model.InspectorModel(sig.copy(), FS, [5.0, 12.0, 16.0], ["A", "F", "A"],
    input_file="sub-001_ses-1_x.smr", channel_data={"RawTorque": sig.copy()},
    torque_channel="RawTorque", sig_raw=sig.copy())
for i in range(3):
    m.go_to(i); m.arrive()
d = tempfile.mkdtemp()
out = exporter_va_v2.write_outputs(m, d, sub_label="sub-001/ses-1", save_pngs=True,
                                   context={"mode": "interactive"})
print(json.dumps({"csv": os.path.isfile(out["csv_file"]),
                  "summaries": len(out["summary_files"]),
                  "warnings": out["warnings"],
                  "twitch": len(overlay_record.record_twitch(m, 0))}))
'''


def test_the_web_core_exports_without_tk():
    r = subprocess.run([sys.executable, '-c', NO_TK_SCRIPT, ROOT],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got == {"csv": True, "summaries": 2, "warnings": [], "twitch": got["twitch"]}
    assert got["twitch"] > 5


# ── The model is the inspector ────────────────────────────────────────────────

def test_model_places_the_same_marks_as_the_window(insp):
    insp.auto_place_enabled = True
    m = _model()
    for i in range(len(TIMES)):
        insp.idx, insp.cur = i, insp.codes[i]
        insp._draw()
        m.go_to(i)
        m.arrive()
        for name in ('onsets', 'offsets', 'mvc_onsets', 'mvc_offsets'):
            assert getattr(m, name).get(i) == getattr(insp, name).get(i), (i, name)
        assert m.view_mvc == insp.view_mvc
    assert m.provisional == insp.provisional
    a, b = m.to_session_dict(), insp.to_session_dict()
    for k in ('onsets', 'offsets', 'mvc_onsets', 'mvc_offsets', 'provisional',
              'viewed', 'joint_angles', 'invalid_trials'):
        assert a[k] == b[k], k


def test_stimulus_on_a_contraction_gets_mvc_marks_or_the_mvc_view():
    # Auto-placement on: provisional MVC marks, shown in the twitch view.
    m = _model()
    m.go_to(1)
    m.arrive()
    assert not m.view_mvc and {(1, 'mvc_onsets'), (1, 'mvc_offsets')} <= m.provisional
    # Off: the MVC view opens, once, so the marks can be placed by hand.
    m = _model()
    m.auto_place_enabled = False
    m.go_to(1)
    m.arrive()
    assert m.view_mvc
    m.view_mvc = False
    m.arrive()
    assert not m.view_mvc


def test_placing_both_mvc_marks_returns_to_the_twitch_view():
    m = _model()
    m.auto_place_enabled = False
    m.go_to(1)
    m.view_mvc = True
    assert m.place_mark('onset', 10.1) is False and m.view_mvc
    assert m.place_mark('offset', 13.9) is True and not m.view_mvc
    assert (1, 'mvc_onsets') not in m.provisional


def test_a_drag_past_the_offset_keeps_the_offset_after_it():
    m = _model()
    m.onsets[0], m.offsets[0] = 5.0, 5.3
    m.move_mark('onsets', 5.5, 0)
    assert m.onsets[0] == 5.5 and m.offsets[0] == pytest.approx(5.51)


def test_nudge_stops_at_the_other_marker():
    m = _model()
    m.go_to(0)
    m.onsets[0], m.offsets[0] = 5.0, 5.0 + 2 / FS
    m._active_mark = 'onsets'
    assert m.nudge_mark(1) == pytest.approx(5.0 + 1 / FS)
    assert m.nudge_mark(1) is None


def test_session_round_trip_through_the_model():
    from twitch_torque.inspector_model import InspectorModel
    m = _model()
    for i in range(3):
        m.go_to(i)
        m.arrive()
    m.toggle_invalid(2)
    saved = json.loads(json.dumps(m.to_session_dict()))
    sig = _recording(250.0, 70.0)
    back = InspectorModel(sig.copy(), FS, TIMES, CODES, channel_data={'RawTorque': sig},
                          torque_channel='RawTorque', session_data=saved)
    assert back.onsets == m.onsets and back.mvc_offsets == m.mvc_offsets
    assert back.invalid_trials == {2} and back.provisional == m.provisional
    assert back.viewed == {0, 1, 2}


# ── Overlays as data ──────────────────────────────────────────────────────────

def test_recorded_overlays_match_what_matplotlib_draws():
    from matplotlib.figure import Figure
    from twitch_torque.overlay_record import record_twitch, record_mvc
    m = _model()
    for i in range(3):
        m.go_to(i)
        m.arrive()
    for i, rec, render in ((0, record_twitch, m.render_twitch_overlays),
                           (1, record_mvc, m.render_mvc_overlays)):
        ax = Figure().add_subplot()
        render(ax, i)
        items = rec(m, i)
        drawn = sorted(ln.get_label() for ln in ax.lines if not ln.get_label().startswith('_'))
        kept = sorted(x['label'] for x in items
                      if x['kind'] in ('vline', 'line') and x.get('label'))
        assert drawn == kept
        assert len(ax.collections) == sum(x['kind'] in ('points', 'fill') for x in items)


# ── Workflow ──────────────────────────────────────────────────────────────────

def test_sub_label_and_events():
    from twitch_torque.workflow import sub_label_for_file, stim_events
    assert sub_label_for_file('/d/sub-002_ses-1_limb-right_250411.txt') == os.path.join('sub-002', 'ses-1')
    assert sub_label_for_file('sub-003_250501.txt') == 'sub-003'
    assert sub_label_for_file('random.txt') == ''
    assert sub_label_for_file('sub-003_x.txt', ' sub-9 ') == 'sub-9'
    t, c = stim_events({'A': [5.0, 1.0], 'F': [3.0, 99.0], 'B': [2.0]}, ['A', 'F'], 50.0)
    assert list(t) == [1.0, 3.0, 5.0] and list(c) == ['A', 'F', 'A']


def test_session_payload_resolves_back(tmp_path):
    from twitch_torque.workflow import session_payload, restore_info
    m = _model()
    rec = tmp_path / 'raw' / 'sub-001_x.smr'
    rec.parent.mkdir()
    rec.write_bytes(b'')
    save_dir = tmp_path / 'derivatives' / 'sub-001' / 'beh'
    p = session_payload(m, str(rec), str(save_dir), marker_source='DigMark',
                        stim_codes=['A', 'F'], filter_settings={}, sub_label='sub-001',
                        settings={'x': 1}, analyst='JA', tool_version='9.9',
                        previous={'custom': 1, 'history': [{'event': 'saved'}]})
    assert p['source_file'] == '../../../raw/sub-001_x.smr'
    assert p['custom'] == 1 and len(p['history']) == 2
    info = restore_info(p, str(save_dir))
    assert os.path.normpath(info['source']) == os.path.normpath(str(rec))
    assert info['stim_codes'] == ['A', 'F'] and info['marker_source'] == 'DigMark'
    # "No filter" is restored as no filter; a session that does not say
    # leaves the choice to the caller.
    assert restore_info({'filter_settings': {}}, '')['filter_settings'] == {}
    assert restore_info({'filter_settings': {'lp': 20.0}}, '')['filter_settings'] == {'lp': 20.0}
    assert restore_info({}, '')['filter_settings'] is None


# ── Group outputs ─────────────────────────────────────────────────────────────

def test_group_outputs(tmp_path):
    from twitch_torque import group as G
    deriv = tmp_path / 'derivatives'
    for sub, peak in (('sub-001', 10.0), ('sub-002', 20.0)):
        d = deriv / sub / 'ses-1' / 'beh'
        d.mkdir(parents=True)
        pd.DataFrame({'Index': [1, 2, 3], 'StimCode': ['A', 'A', 'F'],
                      'JointAngle': ['80deg'] * 3, 'Trial_Invalid': ['', 'INVALID', ''],
                      'Overall_Quality': ['OK', 'OK', 'FLAG'],
                      'MVC_Onset (s)': [np.nan, np.nan, 3.0],
                      'Peak (Nm)': [peak, 99.0, peak * 2]}).to_csv(
            d / f'{sub}_ses-1_limb-left_x_twitch_torque_trials.csv', index=False)
    rows = G.scan_study(str(deriv))
    assert [r['participant'] for r in rows] == ['sub-001', 'sub-002']
    assert rows[0]['limb'] == 'left' and rows[0]['n_trials'] == 3
    rows = G.merge_rows([dict(rows[0], Group='ctl')], rows, [{'name': 'Group'}])
    assert rows[0]['Group'] == 'ctl' and rows[1]['Group'] == ''
    out = G.build_group_outputs(rows, [{'name': 'Group', 'type': 'between'}], str(deriv))
    assert out['n_sessions'] == 2 and out['n_trials'] == 6 and not out['skipped']
    s = pd.read_csv(out['summary_path'])
    assert list(s['TrialType']) == ['resting', 'resting']       # FLAG row left out
    assert list(s['Peak (Nm)_mean']) == [10.0, 20.0]            # INVALID left out
    s_all = pd.read_csv(out['summary_all_path'])
    assert len(s_all) == 4
    path = G.save_design(str(deriv), [{'name': 'Group'}], {'Group': ['ctl']}, rows)
    cols, vals, back = G.load_design(path)
    assert cols == [{'name': 'Group'}] and back[0]['Group'] == 'ctl'
    assert '_csv_path' not in back[0]


def test_output_dir_takes_either_separator(tmp_path):
    """A session saved on Windows stores sub_label 'sub-1\\ses-2'. On macOS,
    Linux and in the browser that once named a single folder, so an update
    wrote its outputs beside the originals instead of over them."""
    from twitch_torque import naming
    want = os.path.join(str(tmp_path), 'derivatives', 'sub-1', 'ses-2', 'beh')
    for label in ('sub-1\\ses-2', 'sub-1/ses-2', 'sub-1/ses-2/'):
        assert naming.output_dir(str(tmp_path), label, create=False) == want
    assert naming.output_dir(str(tmp_path), '', create=False) == \
        os.path.join(str(tmp_path), 'derivatives', 'beh')
