"""
End-to-end test of the headless re-run, using a synthetic Spike2 .txt file
so no study data is touched.

Writes a recording + a session JSON to a temp dir, re-runs it, and checks a
current-schema trials CSV comes out with real VA values in it.

Run:  python test_reprocess_runner.py
"""
import json, os, tempfile, csv
import numpy as np

from twitch_torque import reprocess as rp
from twitch_torque import reprocess_runner as rr
from twitch_torque import reprocess_currency as rc
from twitch_torque.exporter_va_v2 import EXT_COLUMN_ORDER

FS = 1000.0
DUR = 30.0
N = int(FS * DUR)


def build_signal():
    sig = np.zeros(N)

    def tw(amp, tau=0.05):
        tt = np.arange(0, int(0.6 * FS)) / FS
        return amp * (tt / tau) * np.exp(1 - tt / tau)

    def add_tw(t0, amp):
        i = int((t0 + 0.02) * FS)
        w = tw(amp)
        sig[i:i + len(w)] += w

    # MVC 5-12 s at 100 Nm, superimposed twitch at 8.5 s, control at 17 s
    i0, i1, r = int(5 * FS), int(12 * FS), int(0.5 * FS)
    sig[i0:i0 + r] += np.linspace(0, 100, r)
    sig[i0 + r:i1 - r] += 100
    sig[i1 - r:i1] += np.linspace(100, 0, r)
    add_tw(8.5, 5.0)     # SIT
    add_tw(17.0, 25.0)   # RTT  -> VA = 80%
    return sig


def main():
    sig = build_signal()
    stim_times = [8.5, 17.0]

    tmp = tempfile.mkdtemp(prefix="tt_reprocess_")
    rec_path = os.path.join(tmp, "sub-901_ses-1_limb-left_test.smr")
    open(rec_path, "wb").write(b"not a real smr; the parser is injected")

    deriv = os.path.join(tmp, "derivatives", "sub-901")
    os.makedirs(deriv, exist_ok=True)
    json_path = os.path.join(
        deriv, "twitch_torque_sub-901_ses-1_limb-left_test_session.json")

    session = {
        "source_file": os.path.relpath(rec_path, deriv),
        "source_file_abs_hint": rec_path,
        "torque_channel": "RawTorque",
        "stim_codes": ["F"],
        "marker_source": "DigMark",
        "sub_label": "sub-901",
        "filter_settings": {},
        "inspector_session": {
            "schema": 2,
            "onsets":      {f"{stim_times[0]:.6f}": 8.52,  f"{stim_times[1]:.6f}": 17.02},
            "offsets":     {f"{stim_times[0]:.6f}": 9.00,  f"{stim_times[1]:.6f}": 17.50},
            "mvc_onsets":  {f"{stim_times[0]:.6f}": 5.0},
            "mvc_offsets": {f"{stim_times[0]:.6f}": 12.0},
            "joint_angles": {f"{stim_times[0]:.6f}": "80deg"},
            "invalid_trials": [],
        },
    }
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(session, fh, indent=2)

    # Inject the parser: returns (channel_data, sources, fs, stim_data)
    def fake_parse(path):
        return ({"EMG 1": np.zeros(N), "RawTorque": sig},
                ["DigMark"], FS,
                {"DigMark": {"F": list(stim_times)}})
    rr.parse_file = fake_parse

    fails = []
    res = rr.run_one(json_path, derivatives_root=os.path.join(tmp, "derivatives"))
    print("status :", res["status"])
    print("notes  :", res["notes"] or "none")
    print("csv    :", res["csv"])

    if res["status"] != rp.OK:
        fails.append(f"expected OK, got {res['status']}: {res['notes']}")

    if res["csv"] and os.path.isfile(res["csv"]):
        with open(res["csv"], newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.reader(fh))
        header, body = rows[0], rows[1:]
        verdict = rc.classify(header, EXT_COLUMN_ORDER)
        print("currency:", verdict)
        if verdict != rc.CURRENT:
            fails.append(f"re-run output is not current: "
                         f"missing {rc.missing_columns(header, EXT_COLUMN_ORDER)}")

        idx = {h.split(" (")[0].strip(): i for i, h in enumerate(header)}
        va = body[0][idx["VA_percent"]]
        gap = body[0][idx["VA_Control_Gap"]]
        ref = body[0][idx["VA_Gap_Reference"]]
        print(f"trial 1: VA={va}  gap={gap}  ref={ref}")
        if not va or abs(float(va) - 80.0) > 0.05:
            fails.append(f"VA should be 80.0, got {va!r}")
        if abs(float(gap) - 5.0) > 0.01:
            fails.append(f"gap should be 5.0 (17.0 - 12.0), got {gap!r}")
        if ref != "MVC offset":
            fails.append(f"gap reference should be 'MVC offset', got {ref!r}")
    else:
        fails.append("no CSV was written")

    # ── Polarity round-trip ──────────────────────────────────────────────
    # An inverted recording plus flipped=True must reproduce the same VA as
    # the upright recording, because the marks were placed on the flipped
    # trace.
    def fake_parse_inv(path):
        return ({"EMG 1": np.zeros(N), "RawTorque": -sig},
                ["DigMark"], FS, {"DigMark": {"F": list(stim_times)}})

    inv_json = os.path.join(deriv, "twitch_torque_inv_session.json")
    inv_session = dict(session, flipped=True)
    with open(inv_json, "w", encoding="utf-8") as fh:
        json.dump(inv_session, fh)
    rr.parse_file = fake_parse_inv
    r_inv = rr.run_one(inv_json, derivatives_root=os.path.join(tmp, "derivatives"))
    print("inverted+flipped:", r_inv["status"], r_inv["notes"])
    if r_inv["status"] != rp.OK:
        fails.append(f"inverted+flipped should run, got {r_inv}")
    else:
        with open(r_inv["csv"], newline="", encoding="utf-8-sig") as fh:
            rws = list(csv.reader(fh))
        ix = {h.split(" (")[0].strip(): i for i, h in enumerate(rws[0])}
        va_i = rws[1][ix["VA_percent"]]
        if not va_i or abs(float(va_i) - 80.0) > 0.05:
            fails.append(f"flipped re-run VA should be 80.0, got {va_i!r}")

    # A session with no 'flipped' key, on a trace that looks inverted, must
    # be refused rather than guessed at.
    old_json = os.path.join(deriv, "twitch_torque_old_session.json")
    old_session = {k: v for k, v in session.items() if k != "flipped"}
    with open(old_json, "w", encoding="utf-8") as fh:
        json.dump(old_session, fh)
    r_old = rr.run_one(old_json, derivatives_root=os.path.join(tmp, "derivatives"))
    if r_old["status"] != rp.SKIP or r_old["csv"]:
        fails.append(f"old session on inverted trace should SKIP, got {r_old}")
    else:
        print("old session on inverted trace: SKIP (correct)")
    rr.parse_file = fake_parse

    # A session with no marks must be refused, not exported as all-NaN.
    empty_json = os.path.join(deriv, "twitch_torque_empty_session.json")
    empty_session = dict(session)
    empty_session["inspector_session"] = dict(session["inspector_session"],
                                              onsets={})
    with open(empty_json, "w", encoding="utf-8") as fh:
        json.dump(empty_session, fh)
    r2 = rr.run_one(empty_json, derivatives_root=os.path.join(tmp, "derivatives"))
    if r2["status"] != rp.SKIP or r2["csv"]:
        fails.append(f"unmarked session should be SKIP with no CSV, got {r2}")

    # Discovery + batch summary
    found = rr.find_sessions(os.path.join(tmp, "derivatives"))
    print("sessions found:", len(found))
    if len(found) != 4:
        fails.append(f"find_sessions should see 4, saw {len(found)}")
    print("batch summary :", rr.summarise(
        [rr.run_one(p, os.path.join(tmp, "derivatives")) for p in found]))

    print("\n=== RESULT ===")
    print("ALL CHECKS PASSED" if not fails
          else "FAILURES:\n  " + "\n  ".join(fails))
    print(f"\n(temp dir: {tmp})")
    return fails


if __name__ == "__main__":
    raise SystemExit(1 if main() else 0)
