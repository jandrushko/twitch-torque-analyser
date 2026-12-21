"""Provenance, per-trial audit columns, session history, update and audit."""
import csv
import json
import os

import pandas as pd

from twitch_torque import provenance as P
from twitch_torque.version import TOOL_VERSION
from tests.test_overview import _show


def test_marks_changed_counts_every_kind_of_edit():
    old = {"onsets": {"1.0": 1.02, "2.0": 2.02}, "offsets": {"1.0": 1.2},
           "joint_angles": {"1.0": "80deg"}, "invalid_trials": []}
    new = {"onsets": {"1.0": 1.02, "2.0": 2.03, "3.0": 3.02}, "offsets": {},
           "joint_angles": {"1.0": "30deg"}, "invalid_trials": ["2.0"]}
    # moved, added, removed, relabelled, flagged
    assert P.marks_changed(old, new) == 5
    assert P.marks_changed(old, old) == 0


def test_auto_marks_are_unconfirmed_until_touched(insp, tmp_path):
    from twitch_torque.exporter_va_v2 import write_outputs
    _show(insp, 0)
    assert insp._auto_detect_twitch(0)
    insp._draw()
    out = write_outputs(insp, str(tmp_path), save_pngs=False, context={"mode": "interactive"})
    df = pd.read_csv(out["csv_file"])
    assert df.loc[0, "Marks_Unconfirmed"] == "Onset+Offset"
    assert df.loc[0, "Trial_Viewed"] == "yes"
    assert df.loc[1, "Trial_Viewed"] == "no"
    rec = out["record"]
    assert rec["marks"]["marks_auto_unconfirmed"] == 2
    assert rec["tool_version"] == TOOL_VERSION and rec["mode"] == "interactive"

    insp._confirm(0, "onsets")
    insp._confirm(0, "offsets")
    out = write_outputs(insp, str(tmp_path), save_pngs=False)
    df = pd.read_csv(out["csv_file"])
    assert pd.isna(df.loc[0, "Marks_Unconfirmed"]) or df.loc[0, "Marks_Unconfirmed"] == ""


def test_session_round_trip_keeps_the_audit(insp, tk_root):
    from twitch_torque.inspector import TwitchInspectorWindow
    _show(insp, 0)
    insp._auto_detect_twitch(0)
    saved = insp.to_session_dict()
    assert saved["audit_known"] and saved["viewed"] and saved["provisional"]
    w = TwitchInspectorWindow(
        parent=tk_root, sig=insp.sig.copy(), fs=insp.fs, times=list(insp.times),
        codes=list(insp.codes), input_file='x.smr', channel_data=insp.channel_data,
        torque_channel='RawTorque', on_finish=lambda i: None, session_data=saved,
        sig_raw=insp.sig.copy(), filter_settings={})
    try:
        assert w.audit_known
        assert (0, "onsets") in w.provisional and (0, "offsets") in w.provisional
        assert 0 in w.viewed
    finally:
        w.window.destroy()


def test_old_session_says_not_recorded(insp, tk_root):
    from twitch_torque.inspector import TwitchInspectorWindow
    from twitch_torque.exporter_va_v2 import build_results_dataframe
    old = insp.to_session_dict()
    for k in ("audit_known", "viewed", "provisional"):
        old.pop(k)
    old["onsets"] = {f"{insp.times[0]:.6f}": 5.02}
    old["offsets"] = {f"{insp.times[0]:.6f}": 5.3}
    w = TwitchInspectorWindow(
        parent=tk_root, sig=insp.sig.copy(), fs=insp.fs, times=list(insp.times),
        codes=list(insp.codes), input_file='x.smr', channel_data=insp.channel_data,
        torque_channel='RawTorque', on_finish=lambda i: None, session_data=old,
        sig_raw=insp.sig.copy(), filter_settings={})
    try:
        df = build_results_dataframe(w)
        assert df.loc[0, "Marks_Unconfirmed"] == "not recorded"
        assert df.loc[1, "Trial_Viewed"] == "not recorded"
    finally:
        w.window.destroy()


def test_outputs_of_a_version_with_the_same_outputs_are_up_to_date(insp, tmp_path):
    """A release that changes no result (version.SAME_OUTPUTS_AS) must not
    report every study made by the one before it as needing an update."""
    from twitch_torque.exporter_va_v2 import write_outputs, EXT_COLUMN_ORDER
    from twitch_torque.version import SAME_OUTPUTS_AS
    _show(insp, 0)
    insp._auto_detect_twitch(0)
    out = write_outputs(insp, str(tmp_path), save_pngs=False)
    side = P.sidecar_path(out["csv_file"])
    rec = json.load(open(side, encoding="utf-8"))
    for version, want in [(v, "yes") for v in SAME_OUTPUTS_AS] + [("1.2.1", "no")]:
        rec["tool_version"] = version
        json.dump(rec, open(side, "w", encoding="utf-8"))
        rows, _ = P.audit_study(str(tmp_path), EXT_COLUMN_ORDER)
        assert rows[0]["outputs_version"] == version
        assert rows[0]["outputs_up_to_date"] == want, version


def test_edited_csv_is_detected(insp, tmp_path):
    from twitch_torque.exporter_va_v2 import write_outputs, EXT_COLUMN_ORDER
    _show(insp, 0)
    insp._auto_detect_twitch(0)
    out = write_outputs(insp, str(tmp_path), save_pngs=False)
    rows, path = P.audit_study(str(tmp_path), EXT_COLUMN_ORDER)
    assert rows[0]["trials_csv_edited_after_export"] == "no"
    assert rows[0]["outputs_up_to_date"] == "yes" and os.path.isfile(path)
    with open(out["csv_file"], "a", encoding="utf-8") as fh:
        fh.write("\n")
    rows, _ = P.audit_study(str(tmp_path), EXT_COLUMN_ORDER)
    assert rows[0]["trials_csv_edited_after_export"] == "YES"


def test_old_export_log_is_widened_not_broken(tmp_path):
    from twitch_torque.exporter_va_v2 import log_export, derivatives_base, PROVENANCE_LOG
    base = derivatives_base(str(tmp_path))
    os.makedirs(base)
    path = os.path.join(base, PROVENANCE_LOG)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        fh.write("exported_at,trials_csv,n_trials\n2026-01-01T10:00:00,a_trials.csv,12\n")
    log_export(str(tmp_path), os.path.join(base, "b_trials.csv"), n_trials=9,
               record={"mode": "update", "analyst": "AB"})
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["trials_csv"] for r in rows] == ["a_trials.csv", "b_trials.csv"]
    assert rows[0]["n_trials"] == "12" and rows[0]["tool_version"] == ""
    assert rows[1]["tool_version"] == TOOL_VERSION and rows[1]["mode"] == "update"
    assert rows[1]["analyst"] == "AB"


def test_update_appends_history_and_keeps_everything_else(tmp_path, monkeypatch):
    from twitch_torque import reprocess_runner as rr
    from twitch_torque.spike2_smr import ChannelData
    from tests.test_levels import _recording, FS
    sig = _recording(250.0, 70.0)
    cd = ChannelData(RawTorque=sig)
    cd.fs["RawTorque"] = FS
    cd.t_start["RawTorque"] = 0.0
    rec_path = tmp_path / "rec.smr"
    rec_path.write_bytes(b"x")
    monkeypatch.setattr(rr, "parse_file", lambda p: (cd, {}, FS, {"DigMark": {"A": [5.0, 16.0]}}))
    beh = tmp_path / "derivatives" / "twitch_torque" / "beh"
    beh.mkdir(parents=True)
    session = {"saved_at": "2026-01-01T09:00:00", "source_file": str(rec_path),
               "torque_channel": "RawTorque", "marker_source": "DigMark",
               "stim_codes": ["A"], "flipped": False, "filter_settings": {},
               "study_script_field": {"keep": True},
               "inspector_session": {"schema": 2, "onsets": {"5.000000": 5.02},
                                     "offsets": {"5.000000": 5.3}}}
    sj = beh / "rec_twitch_torque_session.json"
    sj.write_text(json.dumps(session))
    r = rr.run_one(str(sj), derivatives_root=str(tmp_path / "derivatives"), save_pngs=True)
    assert r["status"] in ("ok", "repaired"), r["notes"]
    assert r["from_version"] == P.UNRECORDED_VERSION
    after = json.loads(sj.read_text())
    assert after.pop("history")[-1]["action"] == "updated"
    assert after == session                       # nothing else touched
    prov = json.load(open(P.sidecar_path(r["csv"])))
    assert prov["mode"] == "update" and prov["updated_from_version"] == P.UNRECORDED_VERSION
    assert prov["outputs"]["figures"] >= 1
    assert all(not f.endswith(".png") for f in prov["outputs"]["files"])
