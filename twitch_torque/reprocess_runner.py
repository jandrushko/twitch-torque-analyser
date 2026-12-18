"""
twitch_torque.reprocess_runner
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Re-run a saved session headlessly and write current outputs.

Everything the exporter needs is either in the recording or in the session
JSON, so a re-run needs no window and no analyst. This module reconstitutes
the inspector's state as a plain object and hands it to the exporter.

The stand-in is deliberately NOT a TwitchInspectorWindow. Building one
requires a Tk root and a live figure, and a batch of three hundred files
would open and close three hundred of them. The exporter only ever reads
attributes, so an object carrying those attributes is sufficient and is the
honest description of what the exporter actually depends on.

Figures are drawn by the same overlay code as the inspector (overlays.py),
so an update rewrites them as well. The session JSON is never changed
except to append an "updated" entry to its history: the marks in it are
the analyst's, and an update only recomputes from them.
"""

from __future__ import annotations
import json
import os

import numpy as np

from . import reprocess as rp
from .io import parse_file
from .filters import build_filter_fn
from .metrics import calc_metrics
from .overlays import OverlayMixin


class SessionReplay(OverlayMixin):
    """Headless stand-in exposing exactly what the exporter and the figures
    read. The overlays are the inspector's own (overlays.py)."""

    def __init__(self, sig, fs, times, codes, input_file, chan_t0=0.0):
        self.sig = sig
        self.chan_t0 = float(chan_t0)
        self.fs = fs
        self.t = np.arange(len(sig)) / fs
        self.provisional: set = set()     # (trial, mark) never confirmed
        self.times = np.asarray(times, dtype=float)
        self.codes = list(codes)
        self.input_file = input_file
        self.onsets: dict = {}
        self.offsets: dict = {}
        self.mvc_onsets: dict = {}
        self.mvc_offsets: dict = {}
        self.joint_angles: dict = {}
        self.joint_positions: dict = {}
        self.invalid_trials: set = set()
        self.viewed: set = set()
        self.audit_known = False
        self.metrics: dict = {}
        self.filter_settings: dict = {}

    def restore(self, insp_session: dict):
        """Apply saved marks, mapping stim timestamps onto today's indices.

        Schema v2 keys are stim times formatted to 6 dp, which is what makes
        a session survive a different stim-code subset being selected: the
        trial is identified by WHEN it happened, not by where it sat in the
        array. A timestamp with no match today is dropped rather than
        guessed at.
        """
        data = insp_session or {}
        ts_to_idx = {f"{t:.6f}": i for i, t in enumerate(self.times)}
        dropped = 0

        def _map(d):
            nonlocal dropped
            out = {}
            for k, v in (d or {}).items():
                i = ts_to_idx.get(str(k))
                if i is None:
                    dropped += 1
                    continue
                out[i] = v
            return out

        if int(data.get("schema", 1)) >= 2:
            self.onsets = _map(data.get("onsets"))
            self.offsets = _map(data.get("offsets"))
            self.mvc_onsets = _map(data.get("mvc_onsets"))
            self.mvc_offsets = _map(data.get("mvc_offsets"))
            self.joint_angles = _map(data.get("joint_angles"))
            self.invalid_trials = set(
                ts_to_idx[k] for k in (data.get("invalid_trials") or [])
                if str(k) in ts_to_idx)
            self.audit_known = bool(data.get("audit_known", False))
            self.viewed = {ts_to_idx[t] for t in data.get("viewed") or []
                           if t in ts_to_idx}
            self.provisional = {(ts_to_idx[t], n) for t, n in data.get("provisional") or []
                                if t in ts_to_idx}
        else:
            # Legacy v1: integer array-index keys.
            def _int(d):
                return {int(k): v for k, v in (d or {}).items()
                        if v is not None and 0 <= int(k) < len(self.times)}
            self.onsets = _int(data.get("onsets"))
            self.offsets = _int(data.get("offsets"))
            self.mvc_onsets = _int(data.get("mvc_onsets"))
            self.mvc_offsets = _int(data.get("mvc_offsets"))
            self.joint_angles = _int(data.get("joint_angles"))
            self.invalid_trials = set(int(i) for i in
                                      (data.get("invalid_trials") or []))
        return dropped

    def compute_metrics(self):
        for i in range(len(self.times)):
            on, off = self.onsets.get(i), self.offsets.get(i)
            if on is not None and off is not None:
                self.metrics[i] = calc_metrics(
                    self.sig, self.fs, on, off, self.times[i],
                    is_superimposed=(i in self.mvc_onsets),
                    chan_t0=self.chan_t0)


def _joint_positions(channel_data, torque_chan, times, insp_session) -> dict:
    """Position before each stimulus, as the inspector reads it: the saved
    position channel, or for an older session the one found by name."""
    from . import angles as A
    if "angle_channel" in insp_session:
        ch = insp_session.get("angle_channel") or None
    else:
        ch = A.find_position_channel(list(channel_data), exclude=(torque_chan,))
    if not ch or ch not in channel_data:
        return {}
    fs = float(getattr(channel_data, "fs", {}).get(ch, 0.0) or 0.0)
    if fs <= 0:
        return {}
    t0 = float(getattr(channel_data, "t_start", {}).get(ch, 0.0))
    val, _ = A.positions_at(channel_data[ch], fs, t0, times)
    return {i: float(v) for i, v in enumerate(val) if np.isfinite(v)}


def load_session(json_path: str) -> dict:
    with open(json_path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def run_one(json_path: str, derivatives_root: str = "",
            save_pngs: bool = True, write_outputs=None,
            record_history: bool = True) -> dict:
    """Re-run one saved session. Returns a result record.

    Never raises for an unrunnable file: the whole point is to get through a
    batch and report what it could not do, rather than stopping on file 7 of
    300.
    """
    rec = {"json": json_path, "status": rp.SKIP, "notes": [],
           "csv": None, "dropped": 0, "from_version": ""}
    try:
        session = load_session(json_path)
    except Exception as exc:
        rec["notes"].append(f"session JSON unreadable: {exc}")
        return rec
    from . import provenance as P
    rec["from_version"] = P.session_version(session)

    json_dir = os.path.dirname(json_path)

    # Cheap checks first: no point parsing a 4 GB recording to discover the
    # session has no marks in it.
    if not rp.has_marks(session):
        rec["notes"].append("session contains no onset marks")
        return rec

    s_src, path, note = rp.resolve_source(session, json_dir)
    if note:
        rec["notes"].append(note)
    if s_src == rp.SKIP:
        return rec

    try:
        channel_data, _sources, fs, stim_data = parse_file(path)
    except Exception as exc:
        rec["notes"].append(f"could not parse recording: {exc}")
        return rec

    s_ch, chan, note = rp.resolve_channel(session, list(channel_data.keys()))
    if note:
        rec["notes"].append(note)
    if s_ch == rp.SKIP:
        return rec

    # Rebuild the stim list from the codes the session was analysed with.
    source = session.get("marker_source") or next(iter(stim_data), None)
    by_code = stim_data.get(source, {}) if source else {}
    wanted = list(session.get("stim_codes") or by_code.keys())
    pairs = sorted(
        ((float(t), str(c)) for c in wanted for t in by_code.get(c, [])),
        key=lambda p: p[0])
    if not pairs:
        rec["notes"].append("no stimulus events for the saved stim codes")
        return rec
    times = [p[0] for p in pairs]
    codes = [p[1] for p in pairs]

    sig = np.asarray(channel_data[chan], dtype=float)
    # The torque channel's own rate (a .smr can mix rates across channels).
    fs = getattr(channel_data, "rate", lambda _c, d: d)(chan, fs)

    # Polarity.
    #
    # On a Biodex the sign of the torque depends on which leg is in the
    # chair, so roughly half these recordings are negative-going and the
    # analyst's flip decision is part of the analysis, not a warning.
    #
    # A session that RECORDS the decision is replayed exactly. A session
    # written before that was recorded is a different situation: the absence
    # of the key does not mean "not flipped", it means "unknown". Guessing
    # gets it right about half the time and is wrong silently, because an
    # upside-down trace still produces a full set of plausible numbers. So
    # an old session for a trace that looks inverted is refused and sent
    # back to a person.
    if "flipped" in session:
        if session.get("flipped"):
            sig = -sig
            rec["notes"].append("re-applied saved signal flip")
    else:
        ref = float(np.median(sig[::10] if sig.size > 200_000 else sig))
        looks_inverted = (sig.max() - ref) < (ref - sig.min())
        if looks_inverted:
            rec["notes"].append(
                "session predates flip recording and this trace looks "
                "inverted: open it once and save so the decision is stored")
            return rec

    try:
        fn = build_filter_fn(session.get("filter_settings"), fs)
    except ValueError as exc:
        # A different filter, or none, would not reproduce the analysis.
        rec["notes"].append(f"saved filter cannot be built: {exc}")
        return rec
    if fn is not None:
        try:
            sig = fn(sig)
        except Exception as exc:
            # Continuing unfiltered would write results the saved
            # settings did not produce.
            rec["notes"].append(f"saved filter could not be applied: {exc}")
            return rec

    replay = SessionReplay(sig, fs, times, codes, path,
                           chan_t0=getattr(channel_data, "t_start", {}).get(chan, 0.0))
    replay.filter_settings = session.get("filter_settings") or {}
    rec["dropped"] = replay.restore(session.get("inspector_session") or {})
    if rec["dropped"]:
        rec["notes"].append(
            f"{rec['dropped']} saved mark(s) had no matching stimulus today")
    replay.joint_positions = _joint_positions(
        channel_data, chan, times, session.get("inspector_session") or {})
    replay.compute_metrics()
    if not replay.metrics:
        rec["notes"].append("no trials had both onset and offset")
        return rec

    if write_outputs is None:
        from .exporter_va_v2 import write_outputs as _wo
        write_outputs = _wo

    root = derivatives_root or session.get("derivatives_root") or json_dir
    context = {
        "mode": "update",
        "updated_from_version": rec["from_version"],
        "torque_channel": chan,
        "flipped": bool(session.get("flipped", False)),
        "marker_source": source,
        "stim_codes": wanted,
        "session": {"file": os.path.basename(json_path),
                    "saved_at": session.get("saved_at", ""),
                    "saved_by_version": rec["from_version"],
                    "settings_when_saved": session.get("settings") or {}},
        "repairs": [n for n in rec["notes"]],
    }
    try:
        out = write_outputs(replay, root,
                            sub_label=session.get("sub_label", "") or "",
                            save_pngs=save_pngs, context=context)
    except Exception as exc:
        rec["notes"].append(f"export failed: {exc}")
        return rec

    rec["notes"].extend(out.get("warnings") or [])

    if record_history:
        # Append only: every other key, including ones this version does not
        # know (a study's own scripts add some), is written back unchanged.
        session.setdefault("history", []).append(P.history_entry(
            "updated", None, None, from_version=rec["from_version"],
            trials=len(times)))
        try:
            P.save_json_atomic(json_path, session)
        except OSError as exc:
            rec["notes"].append(f"outputs written, but the session history "
                                f"could not be updated: {exc}")

    rec["status"] = rp.REPAIRED if rp.REPAIRED in (s_src, s_ch) else rp.OK
    rec["csv"] = out.get("csv_file")
    rec["n_trials"] = len(times)
    return rec


def find_sessions(derivatives_root: str) -> list:
    """Every saved session, new layout or legacy prefixed name."""
    from . import naming
    from .dataset_session import DatasetSession
    hits = []
    for dirpath, _dirs, files in os.walk(derivatives_root or ""):
        for fn in files:
            # The dataset's queue file shares the suffix; it is not a
            # recording's session.
            if naming.is_session_json(fn) and fn != DatasetSession.FILENAME:
                hits.append(os.path.join(dirpath, fn))
    return sorted(hits)


def summarise(results) -> dict:
    out = {rp.OK: 0, rp.REPAIRED: 0, rp.SKIP: 0}
    for r in results or ():
        out[r.get("status", rp.SKIP)] = out.get(r.get("status", rp.SKIP), 0) + 1
    return out
