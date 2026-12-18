"""
twitch_torque.workflow
~~~~~~~~~~~~~~~~~~~~~~
The steps between opening a recording and saving its session, without a
window: where its outputs go, which stimuli are analysed, and what the saved
session holds. The desktop app (app.py) and the browser edition both use
these, so a session saved by either opens in the other unchanged.
"""

from __future__ import annotations
import datetime
import os

import numpy as np


def sub_label_for_file(filepath: str, override: str = "") -> str:
    """
    The BIDS-style derivatives sub-folder for a recording.

    Parsing priority:
      1. *override* (if non-empty)
      2. sub-XXX/ses-XXX parsed from the file name
      3. sub-XXX alone (no session found)
      4. Empty string: saved directly in derivatives/

    Examples
    --------
    sub-002_ses-1_limb-right_250411.txt  ->  sub-002/ses-1
    sub-003_250501.txt                   ->  sub-003
    random_export.txt                    ->  ""
    """
    override = (override or "").strip()
    if override:
        return override

    bn    = os.path.basename(filepath)
    parts = bn.split('_')
    sub   = next((p for p in parts if p.startswith('sub-')), '')
    ses   = next((p for p in parts if p.startswith('ses-')), '')

    if sub and ses:
        return os.path.join(sub, ses)
    elif sub:
        return sub
    return ''


def stim_events(stim_by_code: dict, chosen: list, end_s: float):
    """Stimulus times and codes for the *chosen* codes, in time order, those
    at or past *end_s* (the end of the torque channel on the event clock)
    dropped. Returns (times, codes) as numpy arrays; both empty when no
    event is left."""
    et, ec = [], []
    for c in chosen:
        times = stim_by_code.get(c, [])
        et.extend(times)
        ec.extend([c] * len(times))
    order = np.argsort(et)
    et = np.array(et)[order]
    ec = np.array(ec)[order]
    mask = et < end_s
    return et[mask], ec[mask]


def session_payload(inspector, source_path: str, save_dir: str, *,
                    marker_source: str, stim_codes: list, filter_settings,
                    sub_label: str, settings: dict, analyst: str,
                    tool_version: str, previous: dict | None = None,
                    saved_at: str | None = None) -> dict:
    """The session JSON for one recording.

    ``source_file`` is stored relative to the session JSON's own folder, so
    it resolves on any machine and any cloud mount point; the absolute path
    is kept only as a human-readable hint. Keys this version does not write
    (a study's own scripts add some) are carried over from *previous*, and
    a "saved" entry is appended to its history.
    """
    from .dataset_session import _to_rel
    from . import provenance as P

    previous = previous or {}
    insp_session = inspector.to_session_dict()
    payload = {
        "saved_at":          saved_at or datetime.datetime.now().isoformat(),
        "tool_version":      tool_version,
        "analyst":           analyst,
        # Relative path, resolved on load from the JSON's own location
        "source_file":       _to_rel(source_path, save_dir),
        # Absolute path kept as a human-readable hint only
        "source_file_abs_hint": source_path,
        "torque_channel":    inspector.torque_channel,
        # Needed to reproduce the analysis without a person present.
        # "flipped" is leg-dependent on a Biodex; "marker_source" stops a
        # re-run guessing the event channel and silently picking Keyboard
        # instead of DigMark.
        "flipped":           bool(getattr(inspector, "flipped", False)),
        "marker_source":     marker_source,
        "fs":                inspector.fs,   # the torque channel's rate
        "stim_codes":        list(stim_codes),
        "filter_settings":   getattr(inspector, 'filter_settings', filter_settings),
        "sub_label":         sub_label,
        # Per-file copy of the analysis settings. The shared definitions
        # file shows only the current state, so this is what ties a
        # particular result to the thresholds it used.
        "settings":          settings,
        "inspector_session": insp_session,
    }
    for k, v in previous.items():
        payload.setdefault(k, v)
    payload["history"] = list(previous.get("history") or []) + [
        P.history_entry("saved", previous or None, insp_session,
                        previous_version=(P.session_version(previous)
                                          if previous else ""))]
    return payload


def restore_info(saved: dict, json_dir: str) -> dict:
    """What a saved session restores before a recording is opened again:
    the recording's path resolved for this machine (from the JSON's own
    folder), the inspector state, stim codes, torque channel and filter."""
    from .dataset_session import _to_abs
    raw_src = saved.get("source_file", "")
    return {
        "source": _to_abs(raw_src, json_dir) if raw_src else "",
        "inspector_session": saved.get("inspector_session"),
        "stim_codes": list(saved.get("stim_codes") or []),
        "torque_channel": saved.get("torque_channel", "") or "",
        # None when the session does not say (older files); {} is "no filter".
        "filter_settings": (saved.get("filter_settings") or {})
        if "filter_settings" in saved else None,
        "marker_source": saved.get("marker_source", "") or "",
    }
